"""BankSync module — Controllers (FastAPI router).

Mounts at `/api/v2/bank/*`. Read-side endpoints:

  GET /bank/transactions → paginated list of BankTransaction rows
  GET /bank/rules        → operator-managed BankRule list
  GET /bank/accounts     → connected Stripe FC accounts

All three derive `store_id` from the JWT principal — pre-JWT
versions accepted an explicit `store_ids` query param, but with
auth in place we trust claims.store_id as the single source of
truth. Owner-umbrella support (multi-store query) lives on the
roadmap but ships with the owner portal migration, not here.

Write-side:

  POST /bank/transactions/{id}/categorize   → tag (+ book on the
                                               daily book; 409 on
                                               a locked day)
  POST /bank/transactions/{id}/uncategorize → clear (+ unbook)
  GET  /bank/categories                     → the store's picker
  POST /bank/rules, PUT /bank/rules/{id}, POST .../toggle,
  DELETE, POST .../apply, POST /bank/rules/reorder
"""
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Database import get_db, lock_store
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import resolve_store_scope
from api.Modules.Auth.Services.principal import (
    has_permission, require_permission,
)
from api.Modules.BankSync.Models import (
    BankRule, BankTransaction, StripeBankAccount,
)
from api.Modules.BankSync.Repositories import (
    BankTransactionFilters,
    find_account_in_store,
    get_rule_by_id,
    list_accounts,
    list_rules,
)
from api.Modules.BankSync.Requests import (
    AcceptSuggestionsRequest,
    AcceptSuggestionsResponse,
    BankAccountListResponse,
    BankAccountNicknameRequest,
    BankAccountRow,
    BankCategoriesResponse,
    BankCategoryGroup,
    BankCategoryOption,
    BankConnectCompleteRequest,
    BankConnectCompleteResponse,
    BankConnectResponse,
    BankRefreshResponse,
    BankRuleApplyReport,
    BankRuleListResponse,
    BankRuleReorderRequest,
    BankRuleResponse,
    BankRuleRow,
    BankRuleToggleRequest,
    BankRuleWriteRequest,
    BankSyncTransactionsResponse,
    BankTransactionListResponse,
    BankTransactionRow,
    BooksCounts,
    CategorizeRequest,
    CategorizeResponse,
    ExpectedResponse,
    ExpectedRow,
    MatchedEntry,
    RowAchPull,
    VendorInvoiceRef,
    VendorPaymentRow,
)
from api.Modules.BankSync.Services.categories import DAILY_GROUP, past_options
from api.Modules.BankSync.Services import (
    DailyBookLockedError,
    TransactionDismissedError,
    RuleApplyReport,
    apply_rule_to_existing,
    bank_category_groups,
    categorize_transaction,
    is_valid_bank_category,
    list_transactions_page,
    uncategorize_transaction,
)
from api.Modules.BankSync.Requests.banks import (
    BuiltinRuleRow, BuiltinRulesResponse, BuiltinRuleSwitchRequest,
)
from api.Modules.BankSync.Controllers.rule_validation import (
    validate_rule_conditions,
)
from api.Modules.DailyBook.Models import DailyLineItem
from api.Modules.RetailPL.Services.expense_categories import category_id
from typing import Any
import logging
from api.Core.Clock import parse_iso_day, utc_now
from api.Core.Money import to_dollars
from api.Modules.BankSync.Requests.accounts import (
    BankBalanceOnDay, BankBalancesOnDayResponse,
)
from api.Modules.BankSync.Services.balances import balances_on


_log = logging.getLogger(__name__)


# Hard cap on connected Stripe FC accounts per store.  Bumped only
# after careful Stripe Customer dashboard cleanup — over-connecting
# leaves orphan FC accounts charging us $0.01 each per refresh.
# Mirrored on the SPA in Bank.tsx's `atCap` calculation.
MAX_BANK_ACCOUNTS_PER_STORE = 6


router = APIRouter()


def _account_labels(db: Session, ids: list[int]) -> dict[int, str]:
    """Bulk-fetch the StripeBankAccount.label for every account_id in
    `ids`. Centralised so the row adapter doesn't N+1."""
    if not ids:
        return {}
    rows = (
        db.query(StripeBankAccount)
          .filter(StripeBankAccount.id.in_(set(ids)))
          .all()
    )
    return {a.id: a.label for a in rows}


def _booked_dates(db: Session, line_ids: list[int]) -> dict[int, str]:
    """line_item_id → ISO report_date for every booked transaction
    on a page, in one query. A line the daily book has since
    deleted simply has no entry (the row then reads as unbooked)."""
    ids = [i for i in line_ids if i]
    if not ids:
        return {}
    rows = (
        db.query(DailyLineItem.id, DailyLineItem.report_date)
          .filter(DailyLineItem.id.in_(set(ids)))
          .all()
    )
    return {int(i): d.isoformat() for i, d in rows if d is not None}


def _entry(line: DailyLineItem) -> MatchedEntry:
    from api.Modules.BankSync.Services.reconcile import line_label
    return MatchedEntry(
        id=int(line.id),
        report_date=line.report_date,
        kind=str(line.kind),
        kind_label=line_label(str(line.kind)),
        amount=float(line.amount or 0),
        note=line.note or "",
    )


def _invoice_ref(bill: Any) -> VendorInvoiceRef:
    return VendorInvoiceRef(
        id=bill.id, invoice_number=bill.number, invoice_date=bill.day,
        total=to_dollars(bill.cents), status="paid" if bill.paid else "open",
        paid_on=bill.paid_on, paid_how=bill.how, check_number=bill.check_number,
    )


def _payment_row(payment: Any, txn: BankTransaction | None = None) -> VendorPaymentRow:
    return VendorPaymentRow(
        vendor_id=payment.vendor_id, vendor_name=payment.vendor,
        total=to_dollars(payment.cents),
        same_check=txn is not None and payment.same_check(txn),
        invoices=[_invoice_ref(bill) for bill in payment.bills],
    )


def _hide_invoices(answers: "dict[int, Any] | None", claims: dict[str, Any]) -> None:
    """Who may not see Purchases is told of no invoice: the row asks as
    any other, and a joined one only says what it is."""
    from api.Modules.BankSync.Services import engine
    if answers is None or has_permission(claims, "purchases", "read"):
        return
    for answer in answers.values():
        answer.invoices = []
        if answer.reason == engine.REASON_VENDOR_INVOICE:
            answer.reason = engine.REASON_NO_RULE


def _hold_row(
    db: Session, claims: dict[str, Any], txn: BankTransaction,
) -> list[int]:
    """Before this row gets another answer (Catalog ``bank_rows.hold``).
    Taking it off a vendor's invoice changes the invoice too, which needs
    Purchases. Returns the invoices it is joined to, for
    ``_let_invoices_go``."""
    from api.Modules.Catalog.Services import bank_rows
    held = bank_rows.hold(db, int(txn.store_id), txn)
    if txn.category_slug != bank_rows.SLUG:
        return []
    if held:
        require_permission(claims, "purchases", "update")
    payment = bank_rows.joined(db, [int(txn.id)]).get(int(txn.id))
    return payment.ids if payment else []


def _audit_asked(
    db: Session, claims: dict[str, Any], rows: "list[BankTransaction]",
) -> None:
    for row in rows:
        _audit_bank_action(
            db, claims=claims, action="bank_row_asks_again",
            target_type="bank_transaction", target_id=str(row.id),
            target_label=(row.description or "")[:160],
            summary="may be a vendor's invoice",
        )


def _let_invoices_go(
    db: Session, claims: dict[str, Any], txn: BankTransaction,
    invoices: list[int],
) -> str:
    """After a joined row got another answer, or none: a row a rule put on
    an expense may be their payment now. Returns the words for the audit
    log."""
    from api.Modules.Catalog.Services import bank_rows
    if not invoices:
        return ""
    db.flush()
    _audit_asked(db, claims, bank_rows.ask_again(db, int(txn.store_id)))
    return f" was={bank_rows.SLUG} invoices={','.join(map(str, invoices))}"


def _txn_row(
    r: BankTransaction, labels: dict[int, str], booked: dict[int, str],
    states: "dict[int, Any] | None" = None,
    answers: "dict[int, Any] | None" = None,
) -> BankTransactionRow:
    line_id = r.daily_line_item_id
    booked_on = booked.get(int(line_id), "") if line_id else ""
    state = (states or {}).get(int(r.id))
    ans = (answers or {}).get(int(r.id))
    pull = ans.ach if ans is not None else None
    return BankTransactionRow(
        id=r.id,
        posted_at=r.posted_at.isoformat() if r.posted_at else "",
        description=r.description or "",
        amount_cents=r.amount_cents,
        amount=r.amount,
        currency=r.currency or "usd",
        status=r.status or "posted",
        category_slug=r.category_slug or "",
        account_id=r.stripe_bank_account_id,
        account_label=labels.get(r.stripe_bank_account_id, ""),
        daily_line_item_id=int(line_id) if line_id and booked_on else None,
        booked_on=booked_on,
        report_date_override=(
            r.report_date_override.isoformat()
            if r.report_date_override else ""
        ),
        bank_date=r.posted_at.date().isoformat() if r.posted_at else "",
        books_status=state.status if state else "",
        matched_entries=[_entry(x) for x in state.lines] if state else [],
        suggestion_count=state.candidates if state else 0,
        dismissed_at=r.dismissed_at.isoformat() if r.dismissed_at else "",
        answer=ans.kind if ans is not None else "",
        review_reason=ans.reason if ans is not None else "",
        suggested_slug=ans.suggested if ans is not None else "",
        transfer_account=ans.other_account if ans is not None else "",
        ach_pull=RowAchPull(
            schedule_id=pull.schedule_id, company=pull.company, stream=pull.stream,
            scheduled_on=pull.scheduled_on, state=pull.state,
            expected_cents=pull.expected_cents, days=pull.days,
            suggested_days=pull.suggested_days,
        ) if pull is not None else None,
        vendor_payment=(
            _payment_row(ans.invoices[0], r)
            if ans is not None and ans.invoices else None
        ),
        vendor_choices=(
            len(ans.invoices) if ans is not None and ans.reason else 0),
    )


def _answers(
    db: Session, store_id: int, rows: list[BankTransaction],
    states: "dict[int, Any] | None", claims: dict[str, Any],
) -> "dict[int, Any] | None":
    """Each row's one answer as this caller may read it, or None when the
    store has the one reconcile engine off (the rows then read exactly as
    before)."""
    from api.Modules.BankSync.Services import engine
    if not engine.enabled(db, store_id):
        return None
    answers = engine.answers(db, store_id, rows, states)
    _hide_invoices(answers, claims)
    return answers


def _books_states(
    db: Session, store_id: int, rows: list[BankTransaction],
) -> "dict[int, Any] | None":
    """The daily-book pill for each row, or None when the store has
    matching off (the rows then read exactly as before)."""
    from api.Modules.BankSync.Services.reconcile import (
        books_states, matching_enabled,
    )
    if not matching_enabled(db, store_id):
        return None
    return books_states(db, store_id, rows)


@router.get("/categories", response_model=BankCategoriesResponse)
def list_categories_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankCategoriesResponse:
    """The store's category picker: daily-book kinds (booking), the
    monthly P&L lines, and the non-posting tags including one
    bank-charge slug per connected account. The SPA renders exactly
    this — it must not carry its own slug list."""
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    groups = bank_category_groups(db, sid)

    def options(pairs: list[tuple[str, str]]) -> list[BankCategoryOption]:
        return [
            BankCategoryOption(slug=slug, label=label) for slug, label in pairs
        ]

    return BankCategoriesResponse(
        groups=[
            BankCategoryGroup(
                label=label, posts_to_daily=label == DAILY_GROUP,
                options=options(pairs),
            )
            for label, pairs in groups
        ],
        past=options(past_options(db, sid, groups)),
    )


@router.get("/transactions", response_model=BankTransactionListResponse)
def list_transactions_route(
    posted_from: str = Query(""),
    posted_to: str = Query(""),
    account_id: str = Query(""),
    category_slug: str = Query(""),
    sign: str = Query("", pattern="^(|credit|debit)$"),
    q: str = Query(""),
    uncategorized_only: bool = Query(False),
    books: str = Query(
        "", pattern="^(|review|matched|dismissed)$",
        description="Daily-book status: review (still needs a person), matched or dismissed.",
    ),
    tab: str = Query(
        "", pattern="^(|to_reconcile|reconciled)$",
        description=(
            "The Bank page's tab: to_reconcile (still needs a person, "
            "the bell's rule), reconciled (the rest), empty = every row."
        ),
    ),
    sort: str = Query("", description="posted, description, category or amount; empty = newest first."),
    dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankTransactionListResponse:
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    filters = BankTransactionFilters.from_query({
        "posted_from": posted_from, "posted_to": posted_to,
        "account_id": account_id, "category_slug": category_slug,
        "sign": sign, "q": q,
        "uncategorized_only": "1" if uncategorized_only else "",
        "sort": sort, "dir": dir, "books": books, "tab": tab,
    })
    from api.Modules.BankSync.Services.reconcile import to_reconcile_clauses
    page_obj = list_transactions_page(
        db, [sid], filters, page=page, per_page=per_page,
        todo=to_reconcile_clauses(db, sid),
    )
    labels = _account_labels(
        db, [r.stripe_bank_account_id for r in page_obj.rows],
    )
    booked = _booked_dates(
        db, [r.daily_line_item_id for r in page_obj.rows],
    )
    states = _books_states(db, sid, page_obj.rows)
    answers = _answers(db, sid, page_obj.rows, states, claims)
    rows = [_txn_row(r, labels, booked, states, answers) for r in page_obj.rows]
    counts = None
    if states is not None:
        from api.Modules.BankSync.Services.reconcile import books_counts
        c = books_counts(db, sid)
        counts = BooksCounts(
            added=c["added"], matched=c["matched"],
            to_review=c["review"], dismissed=c["dismissed"],
        )
    return BankTransactionListResponse(
        rows=rows,
        total=page_obj.total,
        page=page_obj.page,
        per_page=page_obj.per_page,
        total_pages=page_obj.total_pages,
        page_total_cents=page_obj.page_total_cents,
        uncategorized_count=page_obj.uncategorized_count,
        to_reconcile_count=page_obj.to_reconcile_count,
        reconciled_count=page_obj.reconciled_count,
        matching_enabled=states is not None,
        books_counts=counts,
        one_place=answers is not None,
        expected_count=(
            len(_expected(db, claims, sid)) if answers is not None else 0
        ),
    )


def _expected(db: Session, claims: dict[str, Any], sid: int) -> list[Any]:
    """Reconcile → Expected for this caller: the ACH pulls only for
    someone who may see ACH batches (``batches.read``), the checks written
    to vendors for someone who may see Purchases."""
    from api.Core.Clock import store_local_today
    from api.Modules.BankSync.Services import engine
    return engine.expected(
        db, sid, store_local_today(db, sid),
        with_ach=has_permission(claims, "batches", "read"),
        with_invoices=has_permission(claims, "purchases", "read"),
    )


@router.get("/reconcile/expected", response_model=ExpectedResponse)
def expected_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ExpectedResponse:
    """What the books say should reach the bank and no bank row took
    yet: ACH pulls due, check deposits from the daily book, and checks
    written to vendors (BankSync INVARIANTS "One engine"). Read only."""
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    from api.Modules.BankSync.Services import engine
    if not engine.enabled(db, sid):
        return ExpectedResponse(enabled=False)
    from api.Modules.Batches.Controllers.ach import pull_row
    return ExpectedResponse(enabled=True, rows=[
        ExpectedRow(
            kind=e.kind, day=e.day, amount=e.amount_cents / 100.0,
            status=e.status, label=e.label, entry_id=e.entry_id,
            entry_kind=e.entry_kind,
            pull=pull_row(e.pull) if e.pull is not None else None,
            vendor_payment=_payment_row(e.payment) if e.payment is not None else None,
        )
        for e in _expected(db, claims, sid)
    ])


@router.get("/rules", response_model=BankRuleListResponse)
def list_rules_route(
    enabled_only: bool = Query(False),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankRuleListResponse:
    """Operator-managed BankRule list. Order matches the auto-
    categorize sync's evaluation order (priority asc, id tie-break)
    so the rules-manager UI shows what would actually fire first."""
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    rules = list_rules(db, [sid], enabled_only=enabled_only)
    account_filter_ids = [
        r.account_filter_id for r in rules if r.account_filter_id is not None
    ]
    labels = _account_labels(db, account_filter_ids)
    rows = [_adapt_rule(db, r, labels) for r in rules]
    return BankRuleListResponse(rows=rows, total=len(rows))


def _builtin_rules(db: Session, sid: int) -> BuiltinRulesResponse:
    from api.Modules.BankSync.Services.msb_banks import (
        MSB_ACCOUNT, effective_msb_bank, rules_off, store_msb_bank,
    )
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, sid)
    bank = effective_msb_bank(store)
    off = rules_off(store)
    since = getattr(store, "msb_bank_since", None)
    return BuiltinRulesResponse(
        bank_key=bank.key, bank_name=bank.name,
        picked=store_msb_bank(store) is not None,
        since=since.isoformat() if since else "",
        transfer_words=list(bank.transfer_words),
        rules=[
            BuiltinRuleRow(
                words=r.substring, msb_only=r.account == MSB_ACCOUNT,
                on=r.substring not in off,
            )
            for r in bank.rules
        ],
    )


@router.get("/builtin-rules", response_model=BuiltinRulesResponse)
def builtin_rules_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BuiltinRulesResponse:
    """The bank the store's money services run through and its own
    rules, each on or off for this store (Bank & rules). The bank
    itself is picked in Settings → Money services."""
    require_permission(claims, "bank_sync", "read")
    return _builtin_rules(db, resolve_store_scope(claims))


@router.put("/builtin-rules", response_model=BuiltinRulesResponse)
def switch_builtin_rule_route(
    body: BuiltinRuleSwitchRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BuiltinRulesResponse:
    """Turn one of the bank's rules on or off for this store. Only
    the bank rows that come in after it are affected: a row a rule
    already tagged keeps its tag (owner, Q26-Q27)."""
    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    from api.Modules.BankSync.Services.msb_banks import set_rule_on
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, sid)
    try:
        set_rule_on(store, body.words, body.on)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_bank_action(
        db, claims=claims, action="update", target_type="bank_rule",
        target_id=str(sid), target_label=body.words.upper()[:160],
        summary=f"builtin on={body.on}",
    )
    db.commit()
    return _builtin_rules(db, sid)


@router.get("/accounts", response_model=BankAccountListResponse)
def list_accounts_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankAccountListResponse:
    """All connected Stripe Financial Connections accounts for the
    principal's store. Includes both enabled + disconnected accounts
    so the UI can show "previously connected" history; clients filter
    on `enabled` if they only want active ones."""
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    rows = [_adapt_account_row(a) for a in list_accounts(db, [sid])]
    return BankAccountListResponse(rows=rows, total=len(rows))


@router.get("/balances", response_model=BankBalancesOnDayResponse)
def balances_route(
    day: str = Query(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankBalancesOnDayResponse:
    """What each bank account held on a day (INVARIANTS.md "Daily
    balances"). Reading only."""
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    d = parse_iso_day(day, field="day")
    found = balances_on(db, sid, d)
    return BankBalancesOnDayResponse(
        day=d.isoformat(),
        accounts=[
            BankBalanceOnDay(
                account_id=b.account.id, label=b.account.label,
                balance=to_dollars(b.saved.balance_cents) if b.saved else None,
                balance_date=b.saved.balance_date.isoformat() if b.saved else None,
                as_of=b.saved.as_of.isoformat() if b.saved else None,
            )
            for b in found
        ],
        total=to_dollars(sum(b.saved.balance_cents for b in found if b.saved)),
        complete=all(b.saved is not None and b.saved.balance_date == d for b in found),
    )


def _adapt_txn(
    db: Session, txn: BankTransaction, claims: dict[str, Any],
) -> BankTransactionRow:
    """Build the response row for a single BankTransaction."""
    return _adapt_txns(db, int(txn.store_id), [txn], claims)[0]


def _adapt_txns(
    db: Session, store_id: int, txns: list[BankTransaction],
    claims: dict[str, Any],
) -> list[BankTransactionRow]:
    """The response rows for these transactions of one store, as this
    caller may read them, in a fixed number of queries."""
    if not txns:
        return []
    labels = _account_labels(db, [t.stripe_bank_account_id for t in txns])
    booked = _booked_dates(db, [t.daily_line_item_id for t in txns])
    states = _books_states(db, store_id, txns)
    answers = _answers(db, store_id, txns, states, claims)
    return [_txn_row(t, labels, booked, states, answers) for t in txns]


def _is_matched(db: Session, txn: BankTransaction) -> bool:
    from api.Modules.BankSync.Services.reconcile import matched_lines
    return bool(matched_lines(db, txn))


def _find_owned_txn(db: Session, store_id: int, txn_id: int) -> BankTransaction:
    txn = (
        db.query(BankTransaction)
          .filter(
              BankTransaction.id == txn_id,
              BankTransaction.store_id == store_id,
          )
          .one_or_none()
    )
    if txn is None:
        raise HTTPException(
            status_code=404, detail="Bank transaction not found",
        )
    return txn


@router.post(
    "/transactions/{txn_id}/categorize",
    response_model=CategorizeResponse,
)
def categorize_route(
    body: CategorizeRequest,
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategorizeResponse:
    """Tag a transaction with a category and (when the kind is a
    daily-book line item) book the matching DailyLineItem, rolling
    the day's total up the same way a cashier's entry does.

    Idempotent: re-categorizing replaces any prior booked line
    before adding the new one. `post_to_daily=False` keeps the
    metadata-only path; `report_date` moves the line to another day
    and is remembered on the row, so re-tagging later does not walk
    it back to the bank's date (send `null` to clear it). Unknown
    slug → 422; locked day → 409 with the date in the detail so the
    SPA can offer "unlock" or "book on another day".
    """
    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    txn = _find_owned_txn(db, sid, txn_id)
    if not is_valid_bank_category(db, body.target_kind, sid):
        raise HTTPException(
            status_code=422,
            detail={
                "field": "target_kind",
                "message": "Unknown category for this store.",
            },
        )
    invoices = _hold_row(db, claims, txn)
    from api.Modules.BankSync.Services.reconcile import FORCED, line_label as twin_label, reject
    from api.Modules.Monthly.Services.ledger import daily_twins
    twins = daily_twins(db, txn, body.target_kind)
    if twins:
        if body.force:
            # "It is different money" is an answer: not asked again
            # while the row stays on the P&L.
            reject(db, txn, [int(i.id) for i in twins],
                   user_id=int(claims["sub"]), method=FORCED)
        else:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "maybe_in_daily_book",
                    "message": (
                        "This may already be on the daily book. Link it "
                        "to the entry, or say it is different money."
                    ),
                    "candidates": [
                        {
                            "id": int(i.id),
                            "report_date": i.report_date.isoformat(),
                            "kind": str(i.kind),
                            "kind_label": twin_label(str(i.kind)),
                            "amount": int(i.amount_cents or 0) / 100.0,
                            "note": i.note or "",
                        }
                        for i in twins[:5]
                    ],
                },
            )
    try:
        categorize_transaction(
            db, txn, body.target_kind,
            post_to_daily=body.post_to_daily,
            report_date=body.report_date,
            # Omitted keeps the day the row already carries; sent —
            # a date or an explicit null — sets or clears it.
            report_date_explicit="report_date" in body.model_fields_set,
        )
    except TransactionDismissedError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "transaction_dismissed", "message": str(exc)},
        )
    except DailyBookLockedError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "daily_book_locked",
                "report_date": exc.report_date.isoformat(),
                "message": str(exc),
            },
        )
    from api.Modules.BankSync.Services import return_checks
    if body.target_kind == return_checks.SLUG:
        # Which check it is, when only one it can be was typed.
        db.flush()
        return_checks.link_store(db, sid)
    was = _let_invoices_go(db, claims, txn, invoices)
    _audit_bank_action(
        db, claims=claims, action="categorize",
        target_type="bank_transaction", target_id=str(txn.id),
        target_label=(txn.description or "")[:160],
        summary=(
            f"category={body.target_kind} "
            f"booked={'yes' if txn.daily_line_item_id else 'no'}"
            + (" matched=yes" if _is_matched(db, txn) else "")
            + (
                f" day={txn.report_date_override.isoformat()}"
                if txn.report_date_override else ""
            ) + was
        )[:500],
    )
    db.commit()
    db.refresh(txn)
    return CategorizeResponse(transaction=_adapt_txn(db, txn, claims))


@router.post("/suggestions/accept", response_model=AcceptSuggestionsResponse)
def accept_suggestions_route(
    body: AcceptSuggestionsRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AcceptSuggestionsResponse:
    """Reconcile's "Use what you picked last time", for one row or the
    ones shown. The same write path as picking the category by hand, so
    a daily book category books its line and matching links what is
    already there. Only rows still waiting with a suggestion are
    touched; a row whose day is locked or that may already be typed is
    left for a person. One audit row for the batch."""
    from api.Modules.BankSync.Services import engine
    from api.Modules.Catalog.Services import bank_rows
    from api.Modules.Monthly.Services.ledger import daily_twins

    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    bank_rows.hold(db, int(sid))
    txns = db.query(BankTransaction).filter(
        BankTransaction.store_id == sid, BankTransaction.id.in_(set(body.txn_ids)),
    ).order_by(BankTransaction.id).all()
    answers = engine.answers(db, sid, txns, _books_states(db, sid, txns))
    accepted: list[int] = []
    locked = twins = 0
    for txn in txns:
        slug = answers[int(txn.id)].suggested
        if not slug:
            continue
        if daily_twins(db, txn, slug):
            twins += 1
            continue
        nested = db.begin_nested()
        try:
            categorize_transaction(db, txn, slug)
            nested.commit()
            accepted.append(int(txn.id))
        except DailyBookLockedError:
            nested.rollback()
            locked += 1
    if accepted:
        _audit_bank_action(
            db, claims=claims, action="accept_bank_suggestions",
            target_type="bank_transaction", target_id="",
            target_label=f"{len(accepted)} transactions",
            summary=(f"accepted={len(accepted)} ids="
                     + ",".join(str(i) for i in accepted))[:500],
        )
    db.commit()
    return AcceptSuggestionsResponse(
        accepted=len(accepted), locked=locked, maybe_in_daily_book=twins)


@router.post(
    "/transactions/{txn_id}/uncategorize",
    response_model=CategorizeResponse,
)
def uncategorize_route(
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategorizeResponse:
    """Clear a transaction's category and remove any auto-created
    DailyLineItem. The row stays in the table — it just goes back
    to "uncategorized" so it can be re-tagged. A line booked on a
    locked day → 409, same shape as categorize."""
    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    txn = _find_owned_txn(db, sid, txn_id)
    invoices = _hold_row(db, claims, txn)
    previous = txn.category_slug or ""
    try:
        uncategorize_transaction(db, txn)
    except TransactionDismissedError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "transaction_dismissed", "message": str(exc)},
        )
    except DailyBookLockedError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "daily_book_locked",
                "report_date": exc.report_date.isoformat(),
                "message": str(exc),
            },
        )
    was = _let_invoices_go(db, claims, txn, invoices)
    _audit_bank_action(
        db, claims=claims, action="uncategorize",
        target_type="bank_transaction", target_id=str(txn.id),
        target_label=(txn.description or "")[:160],
        summary=(was.strip() or f"was={previous}")[:500],
    )
    db.commit()
    db.refresh(txn)
    return CategorizeResponse(transaction=_adapt_txn(db, txn, claims))


# ── Rule CRUD ────────────────────────────────────────────────


def _adapt_rule(
    db: Session, r: BankRule, labels: dict[int, str] | None = None,
) -> BankRuleRow:
    """One rule on the wire. `labels` is a prefetched
    account_id → label map; the list route passes one so a page of
    rules costs one query instead of N."""
    label = ""
    if r.account_filter_id is not None:
        if labels is None:
            labels = _account_labels(db, [r.account_filter_id])
        label = labels.get(r.account_filter_id, "")
    return BankRuleRow(
        id=r.id,
        enabled=bool(r.enabled),
        priority=r.priority,
        desc_match_type=r.desc_match_type or "",
        desc_match_value=r.desc_match_value or "",
        sign_filter=r.sign_filter or "",
        amount_min_cents=r.amount_min_cents,
        amount_max_cents=r.amount_max_cents,
        account_filter_id=r.account_filter_id,
        account_filter_label=label,
        target_kind=r.target_kind,
        auto_post=bool(r.auto_post),
        post_date_offset_days=int(r.post_date_offset_days or 0),
        description=r.description or "",
        match_count=r.match_count or 0,
        last_matched_at=r.last_matched_at.isoformat() if r.last_matched_at else "",
    )


def _validate_rule_body(
    db: Session, store_id: int, body: BankRuleWriteRequest,
    *, require_condition: bool = True,
) -> None:
    """Cross-field invariants that Pydantic Field() can't express
    on its own. Raises 422 with a `field` hint so the SPA can
    highlight the offending input. `require_condition` is on for
    create (an unconditional rule tags everything); an update of a
    pre-existing rule keeps whatever shape it already had."""
    # One of Retail's names: nobody deletes it while its rule is saved.
    if category_id(body.target_kind) is not None:
        lock_store(db, store_id)
    if not is_valid_bank_category(db, body.target_kind, store_id):
        raise HTTPException(
            status_code=422,
            detail={
                "field": "target_kind",
                "message": "Unknown category for this store.",
            },
        )
    validate_rule_conditions(
        body, require_condition=require_condition,
        account_filter_id=body.account_filter_id,
    )


def _find_owned_rule(db: Session, store_id: int, rule_id: int) -> BankRule:
    r = get_rule_by_id(db, rule_id, store_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Bank rule not found")
    return r


def _validate_account_owned(db: Session, store_id: int, account_id: int | None):
    """Cross-tenant safety: refuse to attach a rule to an account
    that belongs to a different store. Returns silently if the FK
    is None (rule applies to all accounts)."""
    if account_id is None:
        return
    if find_account_in_store(db, account_id, store_id) is None:
        raise HTTPException(
            status_code=422,
            detail={
                "field": "account_filter_id",
                "message": "Account does not belong to this store.",
            },
        )


@router.post("/rules", response_model=BankRuleResponse, status_code=201)
def create_rule_route(
    body: BankRuleWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankRuleResponse:
    require_permission(claims, "bank_sync", "create")
    sid = resolve_store_scope(claims)
    _validate_rule_body(db, sid, body)
    _validate_account_owned(db, sid, body.account_filter_id)
    r = BankRule(
        store_id=sid,
        enabled=body.enabled,
        priority=body.priority,
        desc_match_type=body.desc_match_type,
        desc_match_value=body.desc_match_value.strip(),
        sign_filter=body.sign_filter,
        amount_min_cents=body.amount_min_cents,
        amount_max_cents=body.amount_max_cents,
        account_filter_id=body.account_filter_id,
        target_kind=body.target_kind,
        auto_post=body.auto_post,
        post_date_offset_days=body.post_date_offset_days,
        description=body.description.strip(),
    )
    db.add(r); db.flush()
    applied: RuleApplyReport | None = None
    if body.apply_to_existing:
        applied = apply_rule_to_existing(db, r)
    _audit_bank_action(
        db, claims=claims, action="create", target_type="bank_rule",
        target_id=str(r.id),
        target_label=(r.description or r.desc_match_value or "")[:160],
        summary=f"target={r.target_kind}" + (
            f" applied={applied.tagged} booked={applied.booked}"
            if applied else ""
        ),
    )
    db.commit()
    return BankRuleResponse(
        rule=_adapt_rule(db, r), applied=_apply_report(applied),
    )


def _apply_report(rep: RuleApplyReport | None) -> BankRuleApplyReport | None:
    if rep is None:
        return None
    return BankRuleApplyReport(
        tagged=rep.tagged, booked=rep.booked, locked_skipped=rep.locked_skipped,
        matched=rep.matched, maybe_in_daily_book=rep.maybe_in_daily_book,
    )


@router.post("/rules/reorder", response_model=BankRuleListResponse)
def reorder_rules_route(
    body: BankRuleReorderRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankRuleListResponse:
    """Rewrite priorities so the rules evaluate in the given order
    (first-match-wins, so this is the semantics, not cosmetics).
    Every rule of the store must be listed exactly once — a stale
    list from another tab is refused rather than half-applied."""
    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    rules = list_rules(db, [sid])
    by_id = {r.id: r for r in rules}
    if sorted(body.ids) != sorted(by_id) or len(set(body.ids)) != len(body.ids):
        raise HTTPException(
            status_code=409,
            detail="Rule list is out of date — reload and try again.",
        )
    for pos, rule_id in enumerate(body.ids):
        by_id[rule_id].priority = (pos + 1) * 10
    _audit_bank_action(
        db, claims=claims, action="reorder", target_type="bank_rule",
        target_id=str(sid), target_label="bank rules",
        summary=",".join(str(i) for i in body.ids)[:200],
    )
    db.commit()
    return list_rules_route(enabled_only=False, db=db, claims=claims)


@router.post("/rules/{rule_id}/apply", response_model=BankRuleResponse)
def apply_rule_route(
    rule_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankRuleResponse:
    """Run one rule over the store's still-uncategorised
    transactions now — tagging, and booking on the daily book when
    the rule auto-posts. Rows on a locked day are tagged but not
    booked (`applied.locked_skipped`). Hand-set tags are never
    overridden."""
    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    r = _find_owned_rule(db, sid, rule_id)
    rep = apply_rule_to_existing(db, r)
    _audit_bank_action(
        db, claims=claims, action="apply", target_type="bank_rule",
        target_id=str(r.id),
        target_label=(r.description or r.desc_match_value or "")[:160],
        summary=(
            f"tagged={rep.tagged} booked={rep.booked} "
            f"locked_skipped={rep.locked_skipped}"
        ),
    )
    db.commit()
    return BankRuleResponse(rule=_adapt_rule(db, r), applied=_apply_report(rep))


@router.put("/rules/{rule_id}", response_model=BankRuleResponse)
def update_rule_route(
    body: BankRuleWriteRequest,
    rule_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankRuleResponse:
    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    r = _find_owned_rule(db, sid, rule_id)
    _validate_rule_body(db, sid, body, require_condition=False)
    _validate_account_owned(db, sid, body.account_filter_id)
    r.enabled = body.enabled
    r.priority = body.priority
    r.desc_match_type = body.desc_match_type
    r.desc_match_value = body.desc_match_value.strip()
    r.sign_filter = body.sign_filter
    r.amount_min_cents = body.amount_min_cents
    r.amount_max_cents = body.amount_max_cents
    r.account_filter_id = body.account_filter_id
    r.target_kind = body.target_kind
    r.auto_post = body.auto_post
    r.post_date_offset_days = body.post_date_offset_days
    r.description = body.description.strip()
    _audit_bank_action(
        db, claims=claims, action="update", target_type="bank_rule",
        target_id=str(r.id),
        target_label=(r.description or r.desc_match_value or "")[:160],
        summary=f"target={r.target_kind}",
    )
    db.commit()
    return BankRuleResponse(rule=_adapt_rule(db, r))


@router.post("/rules/{rule_id}/toggle", response_model=BankRuleResponse)
def toggle_rule_route(
    body: BankRuleToggleRequest,
    rule_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankRuleResponse:
    require_permission(claims, "bank_sync", "update")
    sid = resolve_store_scope(claims)
    r = _find_owned_rule(db, sid, rule_id)
    r.enabled = body.enabled
    _audit_bank_action(
        db, claims=claims, action="update", target_type="bank_rule",
        target_id=str(r.id),
        target_label=(r.description or r.desc_match_value or "")[:160],
        summary=f"enabled={r.enabled}",
    )
    db.commit()
    return BankRuleResponse(rule=_adapt_rule(db, r))


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule_route(
    rule_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> None:
    require_permission(claims, "bank_sync", "delete")
    sid = resolve_store_scope(claims)
    r = _find_owned_rule(db, sid, rule_id)
    _audit_bank_action(
        db, claims=claims, action="delete", target_type="bank_rule",
        target_id=str(rule_id),
        target_label=(r.description or r.desc_match_value or "")[:160],
    )
    db.delete(r)
    db.commit()
    return None



# ── Stripe Financial Connections lifecycle ─────────────────


def _require_admin_bank_scope(claims: dict[str, Any], action: str = "read") -> int:
    """Bank-sync mutations are admin-only.  Returns the store_id;
    raises 403 on missing store scope or non-admin role."""
    require_permission(claims, "bank_sync", action)
    return resolve_store_scope(claims)


def _audit_bank_action(
    db: Session, *, claims: dict[str, Any], action: str,
    target_id: str, target_label: str, summary: str = "",
    target_type: str = "bank_account",
) -> None:
    """Per-store operator-audit row for a bank-sync mutation.
    CLAUDE.md invariant #7 — every mutating endpoint records an
    audit row. ``target_type`` defaults to ``bank_account``; rule
    mutations pass ``bank_rule``."""
    from api.Core.Audit import audit_operator
    audit_operator(
        db, claims,
        target_type=target_type,
        target_id=target_id,
        target_label=target_label,
        action=action,
        summary=summary,
    )


@router.post("/connect", response_model=BankConnectResponse)
def connect_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankConnectResponse:
    """Mint a Stripe Financial Connections session.

    Returns the client_secret the SPA hands to
    `stripe.collectFinancialConnectionsAccounts()`.  After Stripe.js
    resolves, the SPA POSTs `sessionId` to `/connect/complete` so
    the server can fetch + persist the linked accounts.

    Enforces the per-store account cap before minting — a session
    that would push the store over `MAX_BANK_ACCOUNTS_PER_STORE`
    returns 409 with a clear message.
    """
    import stripe
    from api.Modules.Billing.Services.config import (
        StripeNotConfiguredError, require_stripe_configured,
        stripe_publishable_key,
    )
    from api.Modules.Billing.Services.customer import ensure_stripe_customer
    from api.Modules.Tenancy.Models import Store

    sid = _require_admin_bank_scope(claims, "update")
    try:
        require_stripe_configured()
    except StripeNotConfiguredError:
        raise HTTPException(
            status_code=503,
            detail=(
                "Bank sync needs Stripe to be configured. "
                "An administrator needs to set STRIPE_SECRET_KEY "
                "in the deployment environment."
            ),
        )

    # Per-store cap — count enabled, non-disconnected accounts only.
    active_count = (
        db.query(StripeBankAccount)
          .filter(
              StripeBankAccount.store_id == sid,
              StripeBankAccount.enabled.is_(True),
              StripeBankAccount.disconnected_at.is_(None),
          )
          .count()
    )
    if active_count >= MAX_BANK_ACCOUNTS_PER_STORE:
        raise HTTPException(
            status_code=409,
            detail=(
                f"You can connect at most "
                f"{MAX_BANK_ACCOUNTS_PER_STORE} bank accounts per "
                f"store.  Disconnect an existing account first."
            ),
        )

    store = db.get(Store, sid)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    customer_id = ensure_stripe_customer(db, store)
    try:
        session = stripe.financial_connections.Session.create(
            account_holder={"type": "customer", "customer": customer_id},
            permissions=["balances", "transactions", "ownership"],
            filters={"countries": ["US"]},
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        _log.warning(
            "bank.connect_failed store_id=%s error=%s", sid, exc,
        )
        raise HTTPException(
            status_code=502,
            detail="Couldn't open the bank-connection flow. "
                   "Try again in a moment.",
        )

    return BankConnectResponse(
        clientSecret=str(session.client_secret),
        sessionId=str(session.id),
        publishableKey=stripe_publishable_key(),
    )


@router.post(
    "/connect/complete", response_model=BankConnectCompleteResponse,
)
def connect_complete_route(
    body: BankConnectCompleteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankConnectCompleteResponse:
    """Persist the FC accounts the user just authorised.

    Called from the SPA after `stripe.collectFinancialConnectionsAccounts()`
    resolves.  Fetches the FC session by id, iterates its accounts,
    upserts each via `upsert_fc_account()`.  Idempotent — re-running
    with the same session id is safe (the upsert dedupes on
    `stripe_account_id`).
    """
    import stripe
    from api.Modules.BankSync.Services.fc_accounts import upsert_fc_account

    sid = _require_admin_bank_scope(claims, "update")
    try:
        session = stripe.financial_connections.Session.retrieve(
            body.sessionId,
            expand=["accounts"],
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        _log.warning(
            "bank.connect_complete_failed store_id=%s session=%s error=%s",
            sid, body.sessionId, exc,
        )
        raise HTTPException(
            status_code=502,
            detail="Couldn't read the bank-connection result. Try again.",
        )

    accounts = getattr(session, "accounts", None)
    data = getattr(accounts, "data", None) or []
    added = 0
    for api_obj in data:
        row = upsert_fc_account(db, sid, api_obj)
        if row is not None:
            added += 1
    db.commit()

    # Audit a single row for the connect event (not one per
    # account) so the audit log stays readable.
    _audit_bank_action(
        db, claims=claims, action="connect_bank",
        target_id=body.sessionId,
        target_label=f"FC session {body.sessionId[:12]}",
        summary=f"{added} account(s) linked",
    )
    db.commit()

    total = (
        db.query(StripeBankAccount)
          .filter(
              StripeBankAccount.store_id == sid,
              StripeBankAccount.disconnected_at.is_(None),
          )
          .count()
    )
    return BankConnectCompleteResponse(
        accounts_added=added,
        accounts_total=total,
    )


@router.post("/disconnect/{account_id}", status_code=204)
def disconnect_account_route(
    account_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> None:
    """Soft-disconnect a connected bank account.  Sets
    `disconnected_at` + flips `enabled` off; historical
    transactions are preserved + still appear in /bank-transactions
    with the account label."""
    sid = _require_admin_bank_scope(claims, "update")
    row = find_account_in_store(db, account_id, sid)
    if row is None:
        # Same opaque 404 for cross-store probes + genuine missing
        # ids — tenancy boundary.
        raise HTTPException(status_code=404, detail="Bank account not found")
    if row.disconnected_at is not None:
        # Already disconnected; no-op + still 204.
        return None
    row.enabled = False
    row.disconnected_at = utc_now()
    _audit_bank_action(
        db, claims=claims, action="disconnect_bank",
        target_id=str(row.id),
        target_label=(row.nickname or row.display_name
                      or row.institution_name or "")[:160],
        summary=f"last4={row.last4 or ''}",
    )
    db.commit()
    return None


@router.post("/refresh", response_model=BankRefreshResponse)
def refresh_balances_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankRefreshResponse:
    """Trigger a manual balance refresh across every connected FC
    account on the principal's store.

    Returns the count of accounts the refresh touched + any
    transient error message from Stripe.  Doesn't 502 on Stripe
    hiccups — those are surfaced in `error` so the SPA can show
    a soft warning without blocking the user."""
    from api.Modules.BankSync.Services.fc_accounts import refresh_bank_balances
    from api.Modules.Tenancy.Models import Store

    sid = _require_admin_bank_scope(claims, "update")
    store = db.get(Store, sid)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    updated, error = refresh_bank_balances(db, store)
    db.commit()
    _audit_bank_action(
        db, claims=claims, action="refresh_bank",
        target_id=str(sid),
        target_label=(store.name or "")[:160],
        summary=f"refreshed={updated} error={error[:80] if error else ''}",
    )
    db.commit()
    return BankRefreshResponse(
        accounts_refreshed=updated, error=error or "",
    )


@router.post(
    "/sync-transactions", response_model=BankSyncTransactionsResponse,
)
def sync_transactions_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankSyncTransactionsResponse:
    """Trigger a manual transaction sync across every connected FC
    account on the principal's store.

    Defaults to the rolling 7-day lookback baked into
    `sync_bank_transactions()` (Stripe FC reports transactions
    retroactively; strict `max(posted_at)` filtering would skip
    late-arriving rows)."""
    from api.Modules.BankSync.Services.sync import sync_bank_transactions
    from api.Modules.Tenancy.Models import Store

    sid = _require_admin_bank_scope(claims, "update")
    store = db.get(Store, sid)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    new_rows, total_seen, last_error = sync_bank_transactions(db, store)
    db.commit()
    _audit_bank_action(
        db, claims=claims, action="sync_bank_transactions",
        target_id=str(sid),
        target_label=(store.name or "")[:160],
        summary=(
            f"new={new_rows} seen={total_seen} "
            f"error={(last_error or '')[:80]}"
        ),
    )
    db.commit()
    return BankSyncTransactionsResponse(
        new_rows=new_rows,
        total_seen=total_seen,
        error=last_error or "",
    )


@router.put(
    "/accounts/{account_id}/nickname",
    response_model=BankAccountRow,
)
def set_account_nickname_route(
    body: BankAccountNicknameRequest,
    account_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankAccountRow:
    """Set (or clear, with empty string) the nickname on a
    connected bank account.  Falls back through display_name →
    institution_name + last4 when blank — the read-side label
    helper handles it.

    Admin-role + same-store gated; cross-tenant ids opaque 404.
    """
    sid = _require_admin_bank_scope(claims, "update")
    row = find_account_in_store(db, account_id, sid)
    if row is None:
        raise HTTPException(status_code=404, detail="Bank account not found")
    # Trim + cap to the column width — Pydantic max_length already
    # caps to 60 but we trim whitespace here to keep stored values
    # clean.
    new_nickname = (body.nickname or "").strip()[:60]
    old_nickname = row.nickname or ""
    if new_nickname == old_nickname:
        # No-op: skip audit + commit.
        return _adapt_account_row(row)
    row.nickname = new_nickname
    _audit_bank_action(
        db, claims=claims, action="rename_bank_account",
        target_id=str(row.id),
        target_label=(new_nickname or row.display_name
                      or row.institution_name or "")[:160],
        summary=(
            f"nickname=({old_nickname!r} → {new_nickname!r}) "
            f"last4={row.last4 or ''}"
        ),
    )
    db.commit()
    return _adapt_account_row(row)


def _adapt_account_row(a: Any) -> BankAccountRow:
    """One connected account as the SPA reads it — the accounts list
    and the nickname endpoint both answer with it, so the SPA can drop
    the rename's answer straight into its TanStack-Query cache."""
    return BankAccountRow(
        id=a.id,
        institution_name=a.institution_name or "",
        display_name=a.display_name or "",
        nickname=a.nickname or "",
        last4=a.last4 or "",
        label=a.label,
        category=a.category or "",
        subcategory=a.subcategory or "",
        currency=a.currency or "usd",
        last_balance_cents=a.last_balance_cents or 0,
        last_balance=a.last_balance,
        last_balance_as_of=(
            a.last_balance_as_of.isoformat()
            if a.last_balance_as_of else ""
        ),
        enabled=bool(a.enabled),
        connected_at=(
            a.connected_at.isoformat() if a.connected_at else ""
        ),
        disconnected_at=(
            a.disconnected_at.isoformat() if a.disconnected_at else ""
        ),
    )

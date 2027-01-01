"""The one reconcile engine: every bank row gets one answer, in one
fixed order, wherever the work starts (owner, 2026-12-16, plan "One
place to reconcile the bank").

Before it, three things looked at the same bank row on their own
clocks: the bank rules (on every sync), the daily book matcher (after
the rules) and the ACH auto-reconcile (last). A rule could book an
ACH pull onto the daily book before the ACH matcher ever saw it, and
"Match now" on the Bank page and "Check now" on ACH batches each ran
only their own part.

For every store (``reconcile_one_place`` is permanent), the bank
sync, "Match now" and "Check now" all call ``run`` and it goes:

1. **A person's answer stands.** Nothing below touches a row a person
   tagged, matched, accepted or dismissed (each step already skips
   them; this order keeps it so).
1b. **Transfers between the store's own accounts** (``transfers.py``,
   owner 2026-12-16): two untagged rows with the bank's transfer words,
   out of one account and into another, same amount, same day, pair up
   as ``internal_transfer`` before anything else can take either one.
   A transfer row is never an ACH pull on amount alone.
1c. **Returned checks** (``return_checks.py``, owner 2026-12-23): a row
   that reads like a returned check is linked to the one typed on
   Returned checks when it is surely that one. A row with those words is
   never an ACH pull on amount alone, and a rule never puts it on a P&L
   line while a typed check has its amount.
1d. **Vendor invoices** (Catalog ``bank_rows.py``, owner 2026-12-31, only
   with Purchases on): a check whose number and amount are an invoice's is
   joined to it. A row an invoice fits is never an ACH pull on amount
   alone. Of the rows a rule puts on the Retail P&L, one waits for each
   invoice whose check or vendor the bank's words name, also when the rule
   tagged it before the invoice came.
2. **ACH pulls** (``ach_auto_reconcile`` on, schedules set): a money
   transfer company's pull takes its bank debit before any rule can
   tag or book it. A debit a rule would tag is never taken on amount
   alone.
3. **Bank rules** on rows still untagged: store rules, then built-in
   ones. Only rows this sync brought in may book a daily line (the
   rule's own "auto post"), exactly as before. A row whose money a
   typed check may already be is left for a person (`TwinGuard`).
4. **ACH again** when a rule put an "MT ACH" tag on a row, so the
   pull it belongs to is linked in the same run.
5. **Daily book match** (``bank_matching`` on): a tagged row whose
   entry is surely on the books is linked, never booked twice.

The daily book is only ever written where it was before (a store
rule's auto post on a fresh row, unchanged); the ACH step reads it.
With the switch off nothing here runs and every caller does exactly
what it did before. ``answers`` gives each row its one answer and,
for a row that still needs a person, the reason, read live.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from sqlalchemy import or_
from sqlalchemy.orm import Session

FEATURE_FLAG = "reconcile_one_place"

# A row's one answer (``answers``).
ON_BOOKS = "on_books"      # booked or matched to a daily book entry
ACH = "ach"                # a money transfer company's ACH pull
PL_LINE = "pl_line"        # a Monthly P&L line (or bank charges)
TAG = "tag"                # another tag that books nothing
TRANSFER = "transfer"      # paired with its other side in another account
RETURNED_CHECK = "returned_check"  # linked to a check on Returned checks
VENDOR_INVOICE = "vendor_invoice"  # joined to the purchase invoice it paid
DISMISSED = "dismissed"    # an admin said it was already handled
VOID = "void"              # the bank voided it
TO_REVIEW = "to_review"    # still needs a person

# Why a row still needs a person, the first that fits.
REASON_ACH_OFF = "ach_amount_off"   # an ACH pull found it, amount differs
REASON_ENTRIES_FIT = "entries_fit"  # daily book entries could be it
REASON_NOT_ON_BOOKS = "not_on_books"  # tagged for the daily book, no entry
REASON_NO_RULE = "no_rule"          # nothing recognised it
REASON_TRANSFER_ALONE = "transfer_alone"  # transfer words, no other side
REASON_RETURNED = "returned_check"  # a returned check: which one?
REASON_VENDOR_INVOICE = "vendor_invoice"  # a vendor's invoice fits it
REASON_INVOICE_CHANGED = "invoice_changed"  # it paid one that was changed since


def enabled(db: Session, store_id: int) -> bool:
    from api.Modules.Billing.Services.feature_flags import opt_in_flag_enabled
    return opt_in_flag_enabled(db, store_id, FEATURE_FLAG)


@dataclass
class RunResult:
    ach_reconciled: int = 0
    ach_review: int = 0
    tagged: int = 0
    matched: int = 0
    transfers: int = 0
    returned: int = 0
    invoices: int = 0


class _Rules:
    """The store's rule chain, for asking "would a rule tag this row?"
    without tagging it."""

    def __init__(self, db: Session, store_id: int) -> None:
        from api.Modules.BankSync.Models import StripeBankAccount
        from api.Modules.BankSync.Services.matcher import enabled_rules
        from api.Modules.Tenancy.Models import Store
        self.db = db
        self.chain = enabled_rules(db, store_id)
        self.store_id = store_id
        self.store = db.get(Store, store_id)
        self.accounts = {
            int(a.id): a for a in
            db.query(StripeBankAccount).filter_by(store_id=store_id)
        }

    def account(self, row: Any) -> Any:
        return self.accounts.get(int(row.stripe_bank_account_id))

    def target(self, row: Any) -> str:
        from api.Modules.BankSync.Services.applier import rule_target
        return rule_target(self.db, row, self.account(row), self.chain)[1]

    def would_tag(self, row: Any) -> bool:
        return bool(self.target(row))


def _ach_on(db: Session, store_id: int) -> bool:
    from api.Modules.BankSync.Services.categories import money_services_on
    from api.Modules.Batches.Models import ACHSchedule
    from api.Modules.Batches.Services import ach_auto
    return ach_auto.enabled(db, store_id) and money_services_on(
        db, store_id,
    ) and bool(
        db.query(ACHSchedule.id).filter_by(store_id=store_id).first())


def run(
    db: Session, store_id: int, *, fresh_ids: Iterable[int] = (),
) -> RunResult:
    """One pass of the fixed order above over the whole store.
    ``fresh_ids`` are the rows this sync inserted: only they may be
    booked by a rule's auto post. Idempotent. Caller commits."""
    from api.Modules.Batches.Services import ach_auto
    from api.Modules.BankSync.Services import reconcile
    from api.Modules.BankSync.Services.applier import apply_rules_to_uncategorized_row

    from api.Modules.BankSync.Services import return_checks, transfers
    from api.Modules.Catalog.Services import bank_rows

    out = RunResult()
    fresh = {int(i) for i in fresh_ids}
    # Before the first bank row is written: whoever joins a row to an
    # invoice holds the store first too.
    purchases = bank_rows.hold(db, store_id)
    rules = _Rules(db, store_id)
    out.transfers = transfers.pair_store(db, store_id)
    out.returned = return_checks.link_store(db, store_id)
    if purchases:
        out.invoices = bank_rows.after_sync(db, store_id)
    ach_on = _ach_on(db, store_id)
    papers = bank_rows.Papers(
        db, store_id,
        reconcile.untagged_rows(db, store_id) if purchases and ach_on else [])
    words = transfers.transfer_words(rules.store)

    def ruled(row: Any) -> bool:
        # A transfer between accounts, a returned check and a row a
        # vendor's invoice fits are never taken as an ACH pull on amount
        # alone, like a row a rule would tag.
        return (
            transfers.has_transfer_words(row.description, words)
            or return_checks.looks_returned(row) or rules.would_tag(row)
            or bool(papers.fits(row)) or papers.asks_again(row)
        )

    if ach_on:
        res = ach_auto.run_store(db, store_id, ruled=ruled)
        out.ach_reconciled += res.reconciled
        out.ach_review += res.review
    ach_tagged = returned_tagged = False
    rows = reconcile.untagged_rows(db, store_id)
    guard = reconcile.plan_twins(db, store_id, rows, rules.target)
    for row in rows:
        if apply_rules_to_uncategorized_row(
            db, row, rules.account(row), allow_auto_post=int(row.id) in fresh,
            guard=guard, rules=rules.chain,
        ):
            out.tagged += 1
            ach_tagged = ach_tagged or str(row.category_slug or "").startswith("mt_ach_")
            returned_tagged = returned_tagged or str(row.category_slug or "") == return_checks.SLUG
    db.flush()
    if returned_tagged:
        # A store rule said "returned check": find which one.
        out.returned += return_checks.link_store(db, store_id)
    if ach_on and ach_tagged:
        res = ach_auto.run_store(db, store_id, ruled=ruled)
        out.ach_reconciled += res.reconciled
        out.ach_review += res.review
    if reconcile.matching_enabled(db, store_id):
        out.matched = reconcile.reconcile_store(db, store_id)
    if reconcile.any_linked(db, store_id, guard.entry_of.values()):
        # A check that found its own row (in either step above) holds
        # no other row back.
        out.tagged += len(release_rows(db, store_id, guard.entry_of, fresh_ids=fresh))
    db.flush()
    return out


def rule_slug(db: Session, txn: Any) -> str:
    """The category the store's rules would give this row ("" = none)."""
    return _Rules(db, int(txn.store_id)).target(txn)


def rule_targets(
    db: Session, store_id: int, *, first: Any = None,
) -> Callable[[Any], str]:
    """What the store's rules would tag a row, for
    `reconcile.plan_twins`. `first` is a rule being applied by hand: it
    speaks before the others."""
    from api.Modules.BankSync.Services.matcher import rule_matches

    rules = _Rules(db, store_id)

    def target(row: Any) -> str:
        if first is not None and rule_matches(first, row):
            return str(first.target_kind)
        return rules.target(row)

    return target


def rows_held(db: Session, store_id: int, amount_cents: int) -> set[int]:
    """The untagged bank rows of this (signed) amount that wait on a
    typed check. Ask before the check changes, then `release_rows`."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services import reconcile
    from api.Modules.Catalog.Services import bank_rows

    bank_rows.hold(db, store_id)
    rows = reconcile.untagged_rows(
        db, store_id, BankTransaction.amount_cents == amount_cents)
    guard = reconcile.plan_twins(db, store_id, rows, rule_targets(db, store_id))
    return {int(t.id) for t in rows} & set(guard.entry_of)


def release_rows(
    db: Session, store_id: int, held: Iterable[int], *,
    fresh_ids: Iterable[int] = (),
) -> list[Any]:
    """What these rows waited on is gone (a person said "No,
    different", or the typed check was linked, deleted or got another
    amount): the rules tag those that wait on nothing now, so the P&L
    is right at once and not at the next sync. No other row is looked
    at. Returns the rows tagged, for the audit log. Caller commits."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services import reconcile
    from api.Modules.BankSync.Services.applier import apply_rules_to_uncategorized_row
    from api.Modules.Catalog.Services import bank_rows

    ids = {int(i) for i in held}
    if not ids or not enabled(db, store_id):
        return []
    bank_rows.hold(db, store_id)
    amounts = {
        int(cents) for (cents,) in
        db.query(BankTransaction.amount_cents)
          .filter(BankTransaction.store_id == store_id,
                  BankTransaction.id.in_(sorted(ids)))
    }
    fresh = {int(i) for i in fresh_ids}
    rules = _Rules(db, store_id)
    rows = reconcile.untagged_rows(
        db, store_id, BankTransaction.amount_cents.in_(sorted(amounts)))
    guard = reconcile.plan_twins(db, store_id, rows, rules.target)
    return [
        row for row in rows
        if int(row.id) in ids and apply_rules_to_uncategorized_row(
            db, row, rules.account(row), allow_auto_post=int(row.id) in fresh,
            guard=guard, rules=rules.chain)
    ]


# ── Reading: each row's one answer ─────────────────────────


@dataclass
class AchLink:
    schedule_id: int | None
    company: str
    stream: str
    scheduled_on: Any
    state: str
    expected_cents: int
    days: list[Any] = field(default_factory=list)
    suggested_days: list[Any] = field(default_factory=list)


@dataclass
class Answer:
    kind: str
    reason: str = ""
    ach: AchLink | None = None
    # A paired transfer: the account on the other side.
    other_account: str = ""
    # Waiting on a person: what the store tagged these words before
    # (Monthly `suggestions.py`). "" = never.
    suggested: str = ""
    # The vendor's invoices: the one payment it is joined to, or while it
    # waits on a person the ones it may be, the likeliest first.
    invoices: list[Any] = field(default_factory=list)


# The questions "same as last time" can answer.
_SUGGESTABLE = (REASON_NO_RULE, REASON_TRANSFER_ALONE)


def _pulls_for(db: Session, store_id: int, ids: Sequence[int]) -> dict[int, Any]:
    from api.Modules.Batches.Models import ACHPull
    if not ids:
        return {}
    return {
        int(p.bank_transaction_id): p for p in
        db.query(ACHPull).filter(
            ACHPull.store_id == store_id,
            ACHPull.bank_transaction_id.in_(list(ids)),
        )
    }


def answers(
    db: Session, store_id: int, txns: Sequence[Any],
    states: dict[int, Any] | None,
) -> dict[int, Answer]:
    """Each row's one answer, and the reason when a person is still
    needed. ``states`` is ``reconcile.books_states`` for the same rows
    (None when the store has matching off). A fixed number of
    queries per page."""
    from api.Modules.Batches.Services import ach_auto, ach_days
    from api.Modules.BankSync.Services import reconcile

    from api.Modules.Batches.Models import ACHSchedule

    pulls = _pulls_for(db, store_id, [int(t.id) for t in txns])
    scheds = {
        ((s.company or "").lower(), str(s.stream)): int(s.id)
        for s in db.query(ACHSchedule).filter(ACHSchedule.store_id == store_id)
    } if pulls else {}
    other_days = ach_days.suggestions_for(db, store_id, pulls.values())
    from api.Modules.BankSync.Services import return_checks, transfers
    from api.Modules.BankSync.Services.categories import (
        counts_on_pl, money_services_on,
    )
    from api.Modules.Catalog.Services import bank_rows
    from api.Modules.Monthly.Services.suggestions import suggestions_for
    from api.Modules.Tenancy.Models import Store

    # Without money services no row is a returned check or waits for the
    # money services' daily book: it needs one of the store's names.
    asks = money_services_on(db, store_id)
    review = set(reconcile._review_slugs())
    words = transfers.transfer_words(db.get(Store, store_id))
    others = transfers.account_labels(db, store_id, list(txns))
    returned = return_checks.linked_checks(db, [int(t.id) for t in txns])
    waiting = return_checks.CheckIndex(
        db, store_id, [t for t in txns if not t.category_slug])
    paid = [int(t.id) for t in txns if t.category_slug == bank_rows.SLUG]
    # Purchases switched off: the link stays and is a plain name.
    joined = bank_rows.joined(
        db, paid) if paid and bank_rows.on(db, store_id) else {}
    out: dict[int, Answer] = {}
    for t in txns:
        tid = int(t.id)
        st = (states or {}).get(tid)
        status = st.status if st is not None else ""
        slug = str(t.category_slug or "")
        pull = pulls.get(tid)
        link = AchLink(
            schedule_id=scheds.get(((pull.company or "").lower(), str(pull.stream))),
            company=str(pull.company), stream=str(pull.stream),
            scheduled_on=pull.scheduled_on, state=str(pull.state),
            expected_cents=int(pull.expected_cents or 0),
            days=ach_auto.parse_days(pull.covered_days),
            suggested_days=other_days.get(int(pull.id), []),
        ) if pull is not None else None
        if t.dismissed_at is not None:
            out[tid] = Answer(DISMISSED)
        elif (t.status or "") == "void":
            out[tid] = Answer(VOID)
        elif status in (reconcile.ADDED, reconcile.MATCHED) or (
            st is None and t.daily_line_item_id
        ):
            out[tid] = Answer(ON_BOOKS)
        elif link is not None and link.state in (ach_auto.RECONCILED, ach_auto.ACCEPTED):
            out[tid] = Answer(ACH, ach=link)
        elif link is not None:
            out[tid] = Answer(TO_REVIEW, REASON_ACH_OFF, ach=link)
        elif slug.startswith("mt_ach_"):
            out[tid] = Answer(ACH)
        elif slug == transfers.TRANSFER_SLUG and int(t.transfer_pair_id or 0) > 0:
            out[tid] = Answer(TRANSFER, other_account=others.get(tid, ""))
        elif slug == return_checks.SLUG and int(t.amount_cents or 0) < 0:
            out[tid] = (
                Answer(RETURNED_CHECK) if tid in returned
                else Answer(TO_REVIEW, REASON_RETURNED if asks else REASON_NO_RULE)
            )
        elif tid in joined:
            out[tid] = Answer(VENDOR_INVOICE, invoices=[joined[tid]])
        elif counts_on_pl(slug):
            out[tid] = Answer(PL_LINE)
        elif slug and slug not in review:
            out[tid] = Answer(TAG)
        elif (
            asks and not slug and not t.not_returned_check
            and return_checks.looks_returned(t)
        ):
            out[tid] = Answer(TO_REVIEW, REASON_RETURNED)
        elif status == reconcile.SUGGESTED:
            out[tid] = Answer(TO_REVIEW, REASON_ENTRIES_FIT)
        elif slug:
            out[tid] = Answer(
                TO_REVIEW, REASON_NOT_ON_BOOKS if asks else REASON_NO_RULE)
        elif transfers.has_transfer_words(t.description, words):
            # The other account has nothing for it: it left the business.
            out[tid] = Answer(TO_REVIEW, REASON_TRANSFER_ALONE)
        elif waiting.fits(t):
            # No words, but a check somebody typed has its amount.
            out[tid] = Answer(TO_REVIEW, REASON_RETURNED)
        else:
            out[tid] = Answer(TO_REVIEW, REASON_NO_RULE)
    asked = [
        t for t in txns
        if out[int(t.id)].kind == TO_REVIEW and out[int(t.id)].ach is None]
    papers = bank_rows.Papers(db, store_id, asked)
    for t in asked:
        answer = out[int(t.id)]
        answer.invoices = papers.fits(t)
        if answer.reason != REASON_NO_RULE:
            continue
        if answer.invoices:
            answer.reason = REASON_VENDOR_INVOICE
        elif papers.asks_again(t):
            answer.reason = REASON_INVOICE_CHANGED
    found = suggestions_for(db, store_id, [
        t for t in asked
        if out[int(t.id)].reason in _SUGGESTABLE
        and not out[int(t.id)].invoices and not papers.needs_its_own_answer(t)
    ])
    for tid, (slug, _source) in found.items():
        out[tid].suggested = slug
    return out


def ach_rows_to_review(db: Session, store_id: int) -> set[tuple[str, str, Any]]:
    """The ACH pulls (company, stream, day) that the Bank page already
    counts, as the bank row they found: a pull in review linked to a
    bank row the To reconcile tab holds. The bell's ACH item leaves
    them out, so one thing to do is counted once."""
    from api.Modules.Batches.Models import ACHPull
    from api.Modules.Batches.Services import ach_auto
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services import reconcile

    rows = (
        db.query(ACHPull.company, ACHPull.stream, ACHPull.scheduled_on)
          .join(BankTransaction, BankTransaction.id == ACHPull.bank_transaction_id)
          .filter(
              ACHPull.store_id == store_id,
              ACHPull.state == ach_auto.REVIEW,
              BankTransaction.store_id == store_id,
              *reconcile.to_reconcile_clauses(db, store_id),
          )
          .all()
    )
    return {((c or "").lower(), s, d) for c, s, d in rows}


# ── Expected: on the books, not in the bank yet ────────────

# The daily book money that should reach the bank by itself: check
# deposits. Written checks clear when the payee cashes them, so they
# are not "expected" on a date. A cash drop is money dropped in the
# office, not the bank (owner, 2026-12-19): it tallies the daily book
# against the companies' reports, so it never waits for the bank.
EXPECTED_LINE_KINDS = ("check_deposit", "held_check_deposit")
# How far back the tab looks (the ACH pulls list's own reach).
EXPECTED_BACK_DAYS = 35
WAITING = "waiting"      # the bank's window is still open
NOT_SEEN = "not_seen"    # the window passed and no bank row took it


@dataclass
class Expected:
    kind: str                 # "ach_pull" | "entry" | "vendor_check"
    day: Any                  # the pull's bank day / the entry's or check's
    amount_cents: int
    status: str
    label: str = ""
    pull: Any = None          # ach_auto.PullView for an ACH pull
    entry_id: int | None = None
    entry_kind: str = ""
    payment: Any = None       # bank_rows.Payment for a vendor's check


def expected(
    db: Session, store_id: int, today: Any, *, with_ach: bool,
    with_invoices: bool,
) -> list[Expected]:
    """What the books say should reach the bank and has no bank row
    yet, newest first: ACH pulls (``with_ach`` and the store's ACH
    switch on) that are due, not seen, waiting for a pick or changed
    since; and, with bank matching on, check deposits typed
    in the daily book that no bank row matched or booked; none of these
    at a store without money services. ``with_invoices``: the checks
    written to vendors (Catalog ``bank_rows``). Read only."""
    from datetime import timedelta

    from api.Modules.BankSync.Services.categories import money_services_on
    from api.Modules.Batches.Services import ach_auto
    from api.Modules.BankSync.Models import BankDailyMatch, BankTransaction
    from api.Modules.BankSync.Services import reconcile
    from api.Modules.Catalog.Services import bank_rows
    from api.Modules.DailyBook.Models import DailyLineItem

    out = [
        Expected(
            kind="vendor_check", day=payment.day, amount_cents=payment.cents,
            status=NOT_SEEN if late else WAITING, label=payment.vendor,
            payment=payment,
        )
        for payment, late in bank_rows.checks_not_seen(db, store_id, today)
    ] if with_invoices else []
    asks = money_services_on(db, store_id)
    if asks and with_ach and ach_auto.enabled(db, store_id):
        for v in ach_auto.list_pulls(db, store_id, today):
            has_row = v.pull is not None and v.pull.bank_transaction_id
            if v.status in (ach_auto.WAITING, ach_auto.NOT_SEEN, ach_auto.CHANGED) or (
                v.status == ach_auto.REVIEW and not has_row
            ):
                out.append(Expected(
                    kind="ach_pull", day=v.bank_day, amount_cents=int(v.expected_cents),
                    status=v.status, label=v.company, pull=v,
                ))
    if asks and reconcile.matching_enabled(db, store_id):
        lo = today - timedelta(days=EXPECTED_BACK_DAYS)
        taken = {
            int(i) for (i,) in db.query(BankDailyMatch.daily_line_item_id).filter(
                BankDailyMatch.store_id == store_id,
                BankDailyMatch.state == reconcile.MATCHED,
            )
        } | {
            int(i) for (i,) in db.query(BankTransaction.daily_line_item_id).filter(
                BankTransaction.store_id == store_id,
                BankTransaction.daily_line_item_id.isnot(None),
            )
        }
        lines = (
            db.query(DailyLineItem)
              .filter(
                  DailyLineItem.store_id == store_id,
                  DailyLineItem.kind.in_(EXPECTED_LINE_KINDS),
                  DailyLineItem.report_date >= lo,
                  DailyLineItem.report_date <= today,
                  DailyLineItem.amount_cents > 0,
              )
              .all()
        )
        for line in lines:
            if int(line.id) in taken:
                continue
            rule = reconcile.MATCH_RULES[reconcile.TAG_FOR_LINE_KIND[str(line.kind)]]
            late = today > line.report_date + timedelta(days=rule.after)
            out.append(Expected(
                kind="entry", day=line.report_date,
                amount_cents=int(line.amount_cents or 0),
                status=NOT_SEEN if late else WAITING,
                label=reconcile.line_label(str(line.kind)),
                entry_id=int(line.id), entry_kind=str(line.kind),
            ))
    out.sort(key=lambda e: (e.day, e.kind, e.entry_id or 0), reverse=True)
    return out

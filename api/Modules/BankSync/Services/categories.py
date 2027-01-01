"""Bank category / slug helpers.

A bank transaction gets tagged with exactly one slug, and the slug
decides where the money lands in the books. Four families:

  1. **Daily-book kinds** (`LINE_ITEM_KINDS`): tagging posts a
     `DailyLineItem` on the day's book — a remote check deposit
     becomes a `check_deposit` line, a utility autopay a
     `cash_expense` line — and the day's total rolls up from there
     exactly as if the cashier had typed it. See `categorize.py`.
     These say how the money MOVED, so they are platform-owned and
     not renameable.

  2. **Monthly P&L lines** (`BANK_PL_CATEGORIES`, slugs `pl_*`):
     nothing touches the daily book. The monthly P&L sums these
     transactions straight into the matching `MonthlyFinancial`
     column (credit-card fees, money-order rent, other income…),
     under the same conditional-lock rule as bank charges: while
     the bank has data for a month, the server's sum wins; when it
     has none, the operator's typed value stands. These say what
     the money was FOR, so the store names them —
     `Monthly.Services.labels` owns the names and this module only
     renders them.

  3. **Retail P&L names** (`rec_*`): a shop's own expense categories
     (RetailPL `expense_categories.py`). Nothing touches a daily book;
     the Retail P&L sums the rows, the Monthly P&L never reads them.

  4. **Non-posting tags** (`BANK_CATEGORIES_NON_POSTING`): internal
     transfers, the MT ACH debits that the ACH-batch module
     reconciles, "ignore". Bank charges (`bank_charge_<last4>`)
     live here too but DO feed the P&L's `bank_charges_total` via a
     prefix match — they predate the `pl_*` family.

**The name picked says whose P&L the money is on, and a store is
offered only its own businesses' names** (owner, 2026-12-30: money
services and Retail share the bank account, not their lists): 1 and 2
and the money services' own tags with `module_money_services` on, 3
with `module_day_close` on (`Businesses`). What is off is not offered,
not accepted, and a rule for it waits (`slug_is_on`); rows already on it
keep it.

`bank_category_groups` is what the SPA renders; `is_valid_bank_
category` is what the server accepts. They used to be two parallel
lists and drifted; now the second is defined as "in the first", so
they cannot.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.DailyBook.Services import BOOK_ONLY_KINDS, LINE_ITEM_KINDS


# Static slugs that don't post to the daily book.
# The static `bank_charge_210 / _230` entries are Nizari's
# (`msb_banks.NIZARI.charge_tags`): a store shows them while it has
# picked Nizari or no bank at all (as before the setting existed),
# and always once it has used them. Other banks get their slugs
# dynamically by `bank_category_groups` via the connected accounts.
BANK_CATEGORIES_NON_POSTING: dict[str, str] = {
    "internal_transfer":  "Internal transfer",
    # A customer's check that came back. The money reaches the P&L only
    # through the check itself on Returned checks (`return_checks.py`).
    "returned_check":     "Returned check",
    # A customer paying a returned check back by Zelle, wire or check.
    # Recorded on the check itself: the money coming home is not income.
    "returned_check_paid": "Returned check paid back",
    "mt_ach_intermex":    "MT ACH — Intermex",
    "mt_ach_maxi":        "MT ACH — Maxi",
    "mt_ach_barri":       "MT ACH — Barri",
    "bank_charge_210":    "Bank charge — ••0210",
    "bank_charge_230":    "Bank charge — ••0230 (MSB)",
    # The bank deposit of checks the store HELD. The cash left the
    # drawer on the day of the hold, so this tag books nothing; the
    # cashier closes the hold with Deposit on the On hold tab of the
    # daily book's Check Deposits box (DailyBook INVARIANTS "Held
    # checks").
    "held_checks_deposited": "Held checks deposited",
    # The day's cash taken to the bank. The daily book already has it as
    # one figure (Cash deposit), so this books nothing: the month-end
    # tally checks the two against each other (Monthly `tally.py`).
    "cash_deposited":     "Cash deposited from the store",
    # Sales tax the store collected and pays to the state: never the
    # store's income or expense, so it stays off the P&L (owner,
    # 2026-11-27, Monthly INVARIANTS "Transactions").
    "sales_tax_paid":     "Sales tax paid",
    "ignore":             "Ignore (don't reconcile)",
}


# A name only a link gives, in no picker and accepted from nobody: the
# bank row that paid a vendor's invoice (Catalog `bank_rows.py`). The
# invoice is on the Retail P&L; the row counts nowhere.
ONLY_A_LINK: dict[str, str] = {"vendor_invoice": "Vendor invoice"}


# slug → the `MonthlyFinancial` column it feeds. Every column here
# is operator-editable on the P&L; tagging bank rows with the slug
# is what turns it into a bank-fed line. Amounts are summed as
# absolutes — the column's sign is decided by which P&L bucket it
# sits in (INCOME_FIELDS / EXPENSE_FIELDS), not by the
# transaction's direction.
#
# The operator-facing LABEL is deliberately not here: it lives in
# `Monthly.Services.labels`, where the store can change it. A slug
# is an identifier and must never move; a label is decoration.
#
# `taxable_sales` / `non_taxable` are absent on purpose. They are
# renameable on the P&L form like any other line, but they must not
# be bank-taggable: the day's sales already reach the books through
# the register close, and tagging the matching bank deposit into
# them would count the same money twice.
BANK_PL_CATEGORIES: dict[str, str] = {
    # Expenses
    "pl_credit_card_fees":   "credit_card_fees",
    "pl_money_order_rent":   "money_order_rent",
    "pl_emaginenet_tech":    "emaginenet_tech",
    "pl_irs_payroll_tax":    "irs_payroll_tax",
    "pl_texas_workforce":    "texas_workforce",
    "pl_other_taxes":        "other_taxes",
    "pl_accounting_charges": "accounting_charges",
    "pl_other_expense_1":    "other_expense_1",
    "pl_other_expense_2":    "other_expense_2",
    "pl_other_expense_3":    "other_expense_3",
    "pl_other_expense_4":    "other_expense_4",
    "pl_other_expense_5":    "other_expense_5",
    # Income
    "pl_mt_commission_in_bank":  "mt_commission_in_bank",
    "pl_rebates_commissions":    "rebates_commissions",
    "pl_bill_payment_charge":    "bill_payment_charge",
    "pl_phone_recargas":         "phone_recargas",
    "pl_boost_mobile":           "boost_mobile",
    "pl_return_check_hold_fees": "return_check_hold_fees",
    "pl_other_income_1":         "other_income_1",
    "pl_other_income_2":         "other_income_2",
    "pl_other_income_3":         "other_income_3",
}

# The one P&L column that is fed by a slug FAMILY rather than a
# single slug: every `bank_charge`, `bank_charge_210`,
# `bank_charge_<last4>` row rolls into it.
BANK_CHARGES_PL_FIELD = "bank_charges_total"


def is_daily_book_kind(slug: str | None) -> bool:
    """True iff `slug` is a DailyBook line-item kind the bank feed
    may book. The held-check kinds (`BOOK_ONLY_KINDS`) are not: only
    the daily book's own hold / deposit flow writes them.

    Pure read of the LINE_ITEM_KINDS registry — no DB.
    """
    if not slug:
        return False
    return slug in LINE_ITEM_KINDS and slug not in BOOK_ONLY_KINDS


def is_bank_charge_family(slug: str | None) -> bool:
    return bool(slug) and (slug == "bank_charge" or str(slug).startswith("bank_charge_"))


# ── Whose tag it is ──────────────────────────────────────────

# The money services' own tags among the "Other" ones.
_MONEY_SERVICES_TAGS = frozenset({
    "returned_check", "returned_check_paid", "held_checks_deposited",
})
_ACH_PREFIX = "mt_ach_"
# The daily book's money out that the Monthly P&L counts.
MONTHLY_BOOK_KINDS = frozenset({
    "cash_purchase", "cash_expense", "check_purchase", "check_expense",
    "payroll_cash", "payroll_check",
})


@dataclass(frozen=True)
class Businesses:
    """What a store does, as the bank has to know it. Read once per
    run: it is asked for every row."""
    money_services: bool
    retail: bool


def businesses(db: Session, store_id: int) -> Businesses:
    from api.Modules.Billing.Services.feature_flags import module_on
    return Businesses(
        money_services=module_on(db, store_id, "module_money_services"),
        retail=module_on(db, store_id, "module_day_close"),
    )


def money_services_on(db: Session, store_id: int) -> bool:
    return businesses(db, store_id).money_services


def is_retail_name(slug: str | None) -> bool:
    """A name of the Retail P&L (`rec_<id>`, `rec_fuel`)."""
    from api.Modules.RetailPL.Services.expense_categories import PREFIX
    return bool(slug) and str(slug).startswith(PREFIX)


def slug_is_on(slug: str | None, does: Businesses) -> bool:
    """Whether the business a tag belongs to is switched on. A bank
    charge, a transfer, "Ignore" are the account's own: always."""
    from api.Modules.Monthly.Services.custom_categories import category_id
    if not slug:
        return True
    if is_retail_name(slug):
        return does.retail
    return does.money_services or not (
        slug in LINE_ITEM_KINDS or slug in BANK_PL_CATEGORIES
        or slug in _MONEY_SERVICES_TAGS or slug.startswith(_ACH_PREFIX)
        or category_id(slug) is not None
    )


def counts_on_monthly_pl(slug: str | None) -> bool:
    """A tag the Monthly P&L sums by itself: a `pl_*` line, a bank
    charge or one of a store's own categories (`plc_<id>`)."""
    from api.Modules.Monthly.Services.custom_categories import category_id

    return bool(slug) and (
        slug in BANK_PL_CATEGORIES or is_bank_charge_family(slug)
        or category_id(slug) is not None
    )


def counts_on_pl(slug: str | None) -> bool:
    """A tag that puts the row on a P&L, the Monthly or the Retail one:
    the same money typed on the daily book would count twice."""
    return counts_on_monthly_pl(slug) or is_retail_name(slug)


def monthly_pl_tags(*, charges: bool = True) -> Any:
    """SQL for `counts_on_monthly_pl`; without the bank's own charges
    when they are asked for apart."""
    from sqlalchemy import or_

    from api.Modules.BankSync.Models import BankTransaction
    slug = BankTransaction.category_slug
    tags: list[Any] = [
        slug.in_(list(BANK_PL_CATEGORIES)), slug.like("plc#_%", escape="#"),
    ]
    if charges:
        tags += [slug == "bank_charge", slug.like("bank#_charge#_%", escape="#")]
    return or_(*tags)


def pl_tags() -> Any:
    """SQL for `counts_on_pl`."""
    from sqlalchemy import or_

    from api.Modules.BankSync.Models import BankTransaction
    return or_(
        monthly_pl_tags(),
        BankTransaction.category_slug.like("rec#_%", escape="#"),
    )


def monthly_field_for(slug: str | None) -> str | None:
    """The MonthlyFinancial column a slug feeds, or None when the
    slug has no P&L effect (daily-book kinds reach the P&L through
    the daily ledger, not directly)."""
    if not slug:
        return None
    if slug in BANK_PL_CATEGORIES:
        return BANK_PL_CATEGORIES[slug]
    if is_bank_charge_family(slug):
        return BANK_CHARGES_PL_FIELD
    return None


def bank_category_label(
    slug: str | None, labels: dict[str, str] | None = None,
) -> str:
    """Operator-friendly label for a category slug.

    Lookup priority:
      1. `ONLY_A_LINK` and `BANK_CATEGORIES_NON_POSTING` static dicts.
      2. `BANK_PL_CATEGORIES` → "P&L · <the store's name for it>".
      3. Dynamic `bank_charge_<last4>` slug → "Bank charge —
         ••<last4>" (so the UI doesn't show the raw slug).
      4. DailyBook line-item kind → titlecase of singular label.
      5. Fall through to the slug itself.

    `labels` is a store's resolved P&L line names
    (`Monthly.Services.resolved_line_labels`). Omitting it renders
    the shipped defaults, which is what a store-less caller (a
    platform report, a log line) wants. A slug that is a row's id
    (`rec_<id>`) reads as the name `labels` has for it (`retail_names`).

    Empty / None slug returns "Uncategorized".
    """
    from api.Modules.Monthly.Services.labels import line_label

    if not slug:
        return "Uncategorized"
    if labels and slug in labels:
        return labels[slug]
    if slug in ONLY_A_LINK:
        return ONLY_A_LINK[slug]
    if slug in BANK_CATEGORIES_NON_POSTING:
        return BANK_CATEGORIES_NON_POSTING[slug]
    if slug in BANK_PL_CATEGORIES:
        return f"P&L · {line_label(labels or {}, BANK_PL_CATEGORIES[slug])}"
    # Dynamic per-account bank-charge slug — render uniformly.
    if slug.startswith("bank_charge_"):
        suffix = slug[len("bank_charge_"):]
        if suffix:
            return f"Bank charge — ••{suffix}"
    # Dynamic per-company ACH tag (any company beyond the three).
    if slug.startswith("mt_ach_") and len(slug) > len("mt_ach_"):
        return f"MT ACH — {slug[len('mt_ach_'):].replace('_', ' ').title()}"
    if slug in LINE_ITEM_KINDS:
        return LINE_ITEM_KINDS[slug][1].title()
    return slug


def retail_names(db: Session, slugs: Iterable[str]) -> dict[str, str]:
    """`rec_` slug → its name, a deleted one's too."""
    from api.Modules.RetailPL.Services.expense_categories import names_of
    return names_of(db, slugs)


def past_options(
    db: Session, store_id: int,
    groups: list[tuple[str, list[tuple[str, str]]]],
) -> list[tuple[str, str]]:
    """What is still on the store's rows and rules and can no longer be
    picked: a deleted name, or one of a business that is switched off.
    The pages need its name; no picker offers it."""
    from api.Modules.Monthly.Services.custom_categories import store_categories
    from api.Modules.Monthly.Services.labels import resolved_line_labels
    offered = {slug for _label, options in groups for slug, _name in options}
    left = sorted(_slugs_in_use(db, store_id) - offered)
    if not left:
        return []
    labels = {
        **resolved_line_labels(db, store_id),
        **{str(c.slug): str(c.name) for c in store_categories(db, store_id)},
        **retail_names(db, left),
    }
    return [
        (slug, bank_category_label(slug, labels).removeprefix("P&L · "))
        for slug in left
    ]


def _slugs_in_use(db: Session, store_id: int) -> set[str]:
    """Every category slug this store has already committed to —
    tagged on a transaction or named by a rule.

    The picker hides P&L slots the store has not claimed, and a
    hidden slug would be a slug the server rejects. A store that
    tagged `pl_other_expense_1` last month and later cleared the
    name would then find its own rule refused, so anything already
    in use stays offered and stays valid whatever its name is.
    """
    from api.Modules.BankSync.Models import BankRule, BankTransaction

    used = {
        str(s or "")
        for (s,) in db.query(BankTransaction.category_slug)
                      .filter(BankTransaction.store_id == store_id)
                      .distinct()
    }
    used |= {
        str(s or "")
        for (s,) in db.query(BankRule.target_kind)
                      .filter(BankRule.store_id == store_id)
                      .distinct()
    }
    used.discard("")
    return used


def _pl_options(
    db: Session, store_id: int | None,
) -> list[tuple[str, str]]:
    """The `pl_*` options for a store's picker, in P&L order and
    under the store's own names.

    A blank slot the store has not named (`other_expense_4` still
    called "Other expense 4") is left out: an unclaimed slot in a
    dropdown is a slug nobody can pick meaningfully, and the list
    is long enough without eight of them. Naming it on the P&L
    categories page is what puts it here. Slots already in use stay
    listed regardless — see `_slugs_in_use`.

    Without a `store_id` there is nobody to have claimed anything,
    so the store-less call lists every line under its shipped
    default. That is the platform's own view of the catalogue, not
    an empty store's.
    """
    from api.Modules.Monthly.Services.labels import (
        MONTHLY_LINE_DEFAULTS, OFFERED_ONLY_IN_USE, custom_line_labels,
        hidden_lines, line_label,
    )

    named: dict[str, str] = {}
    hidden: set[str] = set()
    in_use: set[str] = set()
    hide_unclaimed = store_id is not None
    if store_id is not None:
        named = custom_line_labels(db, store_id)
        # Lines the store hid (Setup → Categories) leave the picker
        # too, unless rows are already on them.
        hidden = hidden_lines(db, store_id)
        if hidden or any(f in OFFERED_ONLY_IN_USE and f not in named
                         for f in BANK_PL_CATEGORIES.values()):
            in_use = _slugs_in_use(db, store_id)

    # P&L order, not slug order: the picker should read like the
    # form the operator already knows.
    ordered = [
        (slug, field)
        for field in MONTHLY_LINE_DEFAULTS
        for slug, mapped in BANK_PL_CATEGORIES.items()
        if mapped == field
    ]
    out: list[tuple[str, str]] = []
    for slug, field in ordered:
        if (
            hide_unclaimed
            and (field in hidden
                 or (field in OFFERED_ONLY_IN_USE and field not in named))
            and slug not in in_use
        ):
            continue
        out.append((slug, line_label(named, field)))
    if store_id is not None:
        # The store's own categories (`plc_<id>`), with the Monthly
        # P&L's transactions on — Monthly INVARIANTS "Store
        # categories".
        from api.Modules.Monthly.Services.custom_categories import (
            category_options,
        )
        out.extend(category_options(db, store_id))
    return out


def _other_options(
    db: Session, store_id: int | None, does: Businesses,
) -> dict[str, str]:
    other = {
        slug: label for slug, label in BANK_CATEGORIES_NON_POSTING.items()
        if slug_is_on(slug, does)
    }
    if store_id is not None:
        _drop_other_banks_charge_tags(db, store_id, other, does)
        from api.Modules.BankSync.Models import StripeBankAccount
        accounts = (
            db.query(StripeBankAccount)
              .filter_by(store_id=store_id)
              .all()
        )
        for a in accounts:
            if not a.last4:
                continue
            stripped = a.last4.lstrip("0") or a.last4
            slug = f"bank_charge_{stripped}"
            # The operator's nickname for the account wins — a
            # store that renamed ••0230 to "MSB checking" should
            # read "Bank charge — MSB checking" here, not a number
            # it has already decided it does not think in.
            other[slug] = f"Bank charge — {a.label}"
        if not does.money_services:
            return other
        # "MT ACH: <company>" for every company on the store's list,
        # not only the three shipped ones: the ACH auto-reconcile
        # (Batches CLAUDE.md) tags a company's pull with it. A tag
        # only; it books nothing.
        from api.Modules.Batches.Services.ach_auto import ach_tag_for
        from api.Modules.Tenancy.Models import Store
        from api.Modules.Transfers.Services.companies import (
            store_mt_company_roster,
        )
        store = db.get(Store, store_id)
        added = {}
        for name, _on in store_mt_company_roster(store):
            slug = ach_tag_for(name)
            if slug not in other:
                added[slug] = f"MT ACH — {name}"
        if added:
            # Listed right after the shipped "MT ACH" tags, not at the
            # bottom below every bank charge, so a person finds them.
            keys = list(other)
            at = max((i for i, k in enumerate(keys) if k.startswith("mt_ach_")),
                     default=len(keys) - 1) + 1
            items = list(other.items())
            other = dict(items[:at] + list(added.items()) + items[at:])
    return other


def _drop_other_banks_charge_tags(
    db: Session, store_id: int, other: dict[str, str], does: Businesses,
) -> None:
    """Take out the fixed bank charge tags of a bank the store did not
    pick (Settings → Money services), all of them at a store without
    money services: its accounts bring their own. A tag the store already used,
    on a row or a rule, stays: a slug it committed to must stay valid
    (`_slugs_in_use`)."""
    from api.Modules.BankSync.Services.msb_banks import (
        MSB_BANKS, effective_msb_bank,
    )
    from api.Modules.Tenancy.Models import Store
    keep = set(
        effective_msb_bank(db.get(Store, store_id)).charge_tags
        if does.money_services else ()
    )
    fixed = {t for b in MSB_BANKS.values() for t in b.charge_tags} - keep
    fixed &= set(other)
    if not fixed:
        return
    used = _slugs_in_use(db, store_id)
    for slug in fixed - used:
        other.pop(slug, None)


# The groups' names in the pickers.
DAILY_GROUP = "Daily book"
MONTHLY_GROUP = "Monthly P&L"
RETAIL_GROUPS = {
    "expense": "Retail P&L: expenses", "income": "Retail P&L: other income",
}
OTHER_GROUP = "Other (no daily-book impact)"


def bank_category_groups(
    db: Session, store_id: int | None = None,
) -> list[tuple[str, list[tuple[str, str]]]]:
    """Grouped `(group_label, [(slug, label), ...])` tuples for
    dropdowns, in the order an operator should read them: what posts to
    today's book, what feeds the month's P&L, a shop's own Retail names,
    and what is only a tag.

    When `store_id` is given the list is the store's: only the groups
    of the businesses it does, P&L lines carry its own names and hide
    the slots it has not claimed, and the "Other" group gains a
    `bank_charge_<last4>` entry per connected account. This is the
    single definition of "a category this store may use" —
    `is_valid_bank_category` reads it rather than keeping a second
    list. Without a store: the money services' whole catalogue.
    """
    does = (
        businesses(db, store_id) if store_id is not None
        else Businesses(money_services=True, retail=False)
    )
    out: list[tuple[str, list[tuple[str, str]]]] = []
    if does.money_services:
        out.append((DAILY_GROUP, [
            (slug, meta[1].title())
            for slug, meta in LINE_ITEM_KINDS.items()
            if slug not in BOOK_ONLY_KINDS
        ]))
        out.append((MONTHLY_GROUP, _pl_options(db, store_id)))
    if does.retail and store_id is not None:
        from api.Modules.RetailPL.Services.expense_categories import (
            bank_options,
        )
        for half, options in bank_options(db, store_id).items():
            out.append((RETAIL_GROUPS[half], options))
    other = _other_options(db, store_id, does)
    return [*out, (OTHER_GROUP, list(other.items()))]


def is_valid_bank_category(
    db: Session, slug: str | None, store_id: int,
) -> bool:
    """True iff `slug` is an acceptable target for a manual
    bank-transaction tag or a `BankRule`.

    Defined as "something `bank_category_groups(store_id)` offers",
    so the picker and the validator cannot disagree — they did
    once, and a slug the SPA showed but the server refused is a
    422 the operator cannot act on.

    One deliberate exception, below: `bank_charge_<last4>` also
    accepts the unstripped form (`bank_charge_0210` beside
    `bank_charge_210`). The picker has only ever offered the
    stripped one, so this costs nothing today and keeps an old row
    or an operator-typed slug from being refused.
    """
    if not slug:
        return False
    if any(
        slug == offered
        for _group, options in bank_category_groups(db, store_id)
        for offered, _label in options
    ):
        return True
    return _is_alias_of_connected_bank_charge(db, slug, store_id)


def _is_alias_of_connected_bank_charge(
    db: Session, slug: str, store_id: int,
) -> bool:
    """`bank_charge_0210` for a store whose account ends 0210 — the
    same slug the picker offers as `bank_charge_210`."""
    if not slug.startswith("bank_charge_"):
        return False
    last4 = slug[len("bank_charge_"):]
    if not last4:
        return False
    from api.Modules.BankSync.Models import StripeBankAccount
    accounts = (
        db.query(StripeBankAccount)
          .filter_by(store_id=store_id)
          .all()
    )
    return any(
        a.last4 and last4 in {a.last4, a.last4.lstrip("0") or a.last4}
        for a in accounts
    )

"""Bank-rule application orchestrator.

Runs the full rule chain (operator `BankRule` → platform-managed
built-in) against an uncategorised bank transaction and tags it.

Sits one layer above the matcher + categorize Services:

  matcher.find_matching_rule    → operator BankRule lookup
  builtin_rules.match_builtin_  → platform built-in lookup
  categorize.categorize_        → write the slug + maybe book a
                                   DailyLineItem

`apply_rules_to_uncategorized_row` is idempotent — rows that
already have a `category_slug` are left untouched so operator
overrides survive a re-sync.

A rule may also carry `post_date_offset_days` — the recurring
version of "this posts a day late": the booked line lands that many
days from the bank's date instead of on it. It only changes which
day is written, never whether one is.

`allow_auto_post` controls whether a matched operator rule with
`auto_post=True` also books a `DailyLineItem`:
  - `True`  for freshly-inserted rows (operator's expressed
            intent on new data) and for an explicit "apply this
            rule now" from the rules page.
  - `False` when backfilling historical rows during a sync (the
            daily book may already be reconciled — let the
            operator post manually or apply the rule on purpose).

A locked day never gets a line: the tag is kept, the booking is
skipped, and the outcome says so, so the transactions page can
show "day locked" instead of silently doing nothing.

A rule asks first (INVARIANTS): a row a rule would put on a P&L line
while the daily book already has a typed check of that amount is left
untagged for a person, the way a person's own click is stopped
(409 `maybe_in_daily_book`). `reconcile.TwinGuard` decides.

Built-in rules NEVER post to the daily book regardless — the
`post_to_daily=False` is hard-coded for them per CLAUDE.md.

Caller commits.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.BankSync.Services.builtin_rules import (
    match_builtin_bank_rule,
)
from api.Modules.BankSync.Services.categorize import (
    DailyBookLockedError,
    bank_date_for,
    categorize_transaction,
)
from api.Modules.BankSync.Services.categories import (
    is_daily_book_kind,
)
from api.Modules.BankSync.Services.matcher import (
    find_matching_rule,
    rule_matches,
)


@dataclass(frozen=True)
class ApplyOutcome:
    tagged: bool
    booked: bool = False
    locked_skipped: bool = False
    # Linked to an entry already on the daily book instead of booked
    # (store has matching on — INVARIANTS.md "Matching").
    matched: bool = False


def _matched(db: Session, row: Any) -> bool:
    from api.Modules.BankSync.Services.reconcile import matched_lines
    return bool(matched_lines(db, row))


def rule_booking_date(rule: Any, row: Any) -> date | None:
    """The day `rule` wants this row booked on, or None for the
    bank's own date. A rule cannot name an absolute day — it fires
    on rows the operator has not seen yet — so it carries a shift
    in days from the bank's date instead: -1 for the remote deposit
    the bank posts the next morning."""
    offset = int(rule.post_date_offset_days or 0)
    if offset == 0:
        return None
    return bank_date_for(row) + timedelta(days=offset)


def _apply_rule(db: Session, row: Any, rule: Any, *, allow_auto_post: bool) -> ApplyOutcome:
    post = bool(rule.auto_post and allow_auto_post)
    # The shifted day is the rule's intent, so it is stored on the
    # row (`report_date_explicit`) even when the booking is skipped:
    # unlocking the day later and re-tagging still lands on the day
    # the operator meant.
    booking_date = rule_booking_date(rule, row)
    explicit = booking_date is not None
    try:
        categorize_transaction(
            db, row, rule.target_kind, rule=rule,
            post_to_daily=post, report_date=booking_date,
            report_date_explicit=explicit,
            is_daily_book_kind=is_daily_book_kind,
        )
    except DailyBookLockedError:
        # Keep the tag, skip the line: a closed day is not ours to
        # reopen from a bank feed.
        categorize_transaction(
            db, row, rule.target_kind, rule=rule,
            post_to_daily=False, report_date=booking_date,
            report_date_explicit=explicit,
            is_daily_book_kind=is_daily_book_kind,
        )
        return ApplyOutcome(
            tagged=True, booked=False, locked_skipped=True,
            matched=_matched(db, row),
        )
    return ApplyOutcome(
        tagged=True, booked=bool(row.daily_line_item_id),
        matched=_matched(db, row),
    )


def _held(db: Session, guard: Any, row: Any, slug: str) -> bool:
    """Whether its money may be in already, so the rule must not put it
    on a P&L line: a typed check, one the store wrote
    (`reconcile.plan_twins`) or a customer's that came back
    (`return_checks.holds`); or a vendor's invoice the bank names
    (`bank_rows.Papers.keep_back`). A row whose invoice was changed waits
    for a person, whatever the rule says (`asks_again`)."""
    from api.Modules.BankSync.Services import return_checks
    from api.Modules.BankSync.Services.categories import counts_on_pl

    if guard is not None and guard.papers.asks_again(row):
        return True
    if not counts_on_pl(slug):
        return False
    return (
        guard is not None and (
            int(row.id) in guard.entry_of or guard.papers.keeps_back(row))
    ) or return_checks.holds(db, row)


def rule_target(
    db: Session, row: Any, account: Any, rules: list[Any] | None = None,
) -> tuple[Any, str]:
    """`(store rule or None, category)` the rule chain would give
    `row`: the store's rules first, then its bank's built-in ones.
    ("" when nothing recognises it.) A rule for a business that is
    switched off is not asked (`matcher.enabled_rules`)."""
    from api.Modules.Tenancy.Models import Store

    rule = find_matching_rule(db, row.store_id, row, rules)
    if rule is not None:
        return rule, str(rule.target_kind)
    # The store's bank (Settings → Money services) decides which
    # built-in rules apply; `db.get` reads it from the session's
    # identity map after the first row.
    return None, match_builtin_bank_rule(
        row, account, db.get(Store, row.store_id)) or ""


def apply_rules_to_uncategorized_row(
    db: Session, row: Any, account: Any, *, allow_auto_post: bool,
    guard: Any = None, rules: list[Any] | None = None,
) -> bool:
    """Apply the rule chain to `row`. Returns True iff the row
    was tagged. `guard` is the run's `reconcile.TwinGuard`: a row it
    holds stays for a person.

    Order matters:
      1. Operator BankRule chain (lowest priority first). If a
         rule matches, tag the row + maybe book a DailyLineItem
         when `auto_post AND allow_auto_post`.
      2. Built-in (platform-managed) rule chain. If a built-in
         matches, tag the row WITHOUT posting to the daily book.
      3. Otherwise leave the row uncategorised.
    """
    # A dismissed row was handled by an admin: rules leave it alone.
    if row.category_slug or row.dismissed_at is not None:
        return False

    rule, slug = rule_target(db, row, account, rules)
    if _held(db, guard, row, slug):
        return False
    if rule is not None:
        return _apply_rule(db, row, rule, allow_auto_post=allow_auto_post).tagged
    if slug:
        categorize_transaction(
            db, row, slug,
            rule=None,
            post_to_daily=False,
            is_daily_book_kind=is_daily_book_kind,
        )
        return True

    return False


@dataclass(frozen=True)
class RuleApplyReport:
    """What applying ONE rule to the store's existing uncategorised
    rows did — the numbers the operator sees in the toast."""
    tagged: int = 0
    booked: int = 0
    locked_skipped: int = 0
    matched: int = 0
    # Left for a person: the daily book may have them already.
    maybe_in_daily_book: int = 0


def apply_rule_to_existing(
    db: Session, rule: Any, *, allow_auto_post: bool = True,
) -> RuleApplyReport:
    """Run one rule over every still-uncategorised transaction in
    its store. This is the "apply now" the operator asks for when
    they create a rule from a transaction they have already seen —
    unlike the sync backfill it books by default, because the
    operator just said so. Locked days are still skipped.

    Only uncategorised rows are touched: a rule never overrides a
    tag someone set by hand. A row the daily book may already have
    is left for a person. Caller commits.
    """
    from api.Modules.BankSync.Services import engine, reconcile
    from api.Modules.BankSync.Services.categories import (
        businesses, slug_is_on,
    )
    from api.Modules.Catalog.Services import bank_rows

    if not rule.enabled or not slug_is_on(
        str(rule.target_kind), businesses(db, int(rule.store_id)),
    ):
        return RuleApplyReport()
    bank_rows.hold(db, int(rule.store_id))
    rows = reconcile.untagged_rows(db, int(rule.store_id))
    guard = reconcile.plan_twins(
        db, int(rule.store_id), rows,
        engine.rule_targets(db, int(rule.store_id), first=rule))
    tagged = booked = locked = matched = maybe = 0
    for row in rows:
        fires = rule_matches(rule, row)
        if not fires:
            continue
        if _held(db, guard, row, str(rule.target_kind)):
            maybe += 1
            continue
        out = _apply_rule(db, row, rule, allow_auto_post=allow_auto_post)
        tagged += 1
        booked += int(out.booked)
        locked += int(out.locked_skipped)
        matched += int(out.matched)
    return RuleApplyReport(
        tagged=tagged, booked=booked, locked_skipped=locked, matched=matched,
        maybe_in_daily_book=maybe,
    )

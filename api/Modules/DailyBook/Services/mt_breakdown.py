"""Per-company Money Transfer breakdown for the daily-book editor.

Phase 3 of the daily-book redesign. The legacy Jinja MT table let
cashiers enter per-company amount/fees/federal_tax/commission for
each daily report; values persisted to `MoneyTransferSummary` and
the grand total mirrored into `DailyReport.money_transfer` so the
receipts tab stayed in sync.

This module wraps two flows:

  • `read_mt_breakdown(db, store_id, date)` — returns one row per
    company configured for the store. Each row carries both the
    saved values (`MoneyTransferSummary`, if any) AND the auto-fill
    defaults (from `summarize_transfers_for_day`). The React editor
    uses saved-when-present, auto-otherwise — so a fresh day pre-
    fills from the employee transfer log and overridden days keep
    the operator's edits.

  • `replace_mt_breakdown(db, store_id, date, rows)` — bulk-replace
    semantics: every `MoneyTransferSummary` row for (store, date) is
    deleted + recreated from `rows`. The `DailyReport.money_transfer`
    field is updated to the grand sum so the daily P&L stays
    consistent in one transaction. Caller commits.

Services (bill payments, top-ups, recharges) ride the same two flows:
`MTBreakdown.services` carries the saved `MoneyServiceSummary` rows,
and `replace_mt_breakdown(..., services=[...])` replaces them in the
same transaction. The day's mirrored `money_transfer` is the grand
total of transfers AND services — the In column's "Services" box.
`services=None` (a caller that only knows transfers, e.g. the
Intermex import) leaves the day's services untouched and still
counts them in the total.

Debit card and payouts: each company row also carries `debit_card`
(sends the customers paid on the company's card terminal: no cash in
the drawer) and `payouts` (cash paid out to recipients). Both come OFF
the company's total, so `money_transfer` and the By company figure are
the cash the company's drop is checked against. Zero (NULL) on every
row saved before they existed, so those days read as before.

Locked-day guard: writes are refused when the daily report's lock
is set — matches the contract on
`update_daily_report` (DailyReportLockedError → HTTP 403).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from api.Modules.DailyBook.Services.reports import (
    DailyReportLockedError,
    ensure_daily_report,
    refresh_carry,
)
from api.Modules.DailyBook.Services.transfers_summary import (
    summarize_transfers_for_day,
)
from api.Core.Clock import utc_now
from api.Core.Money import to_cents


@dataclass
class MTRow:
    """One company's saved + auto values for the breakdown table.

    `saved_*` carries what the operator last typed (zeros if the
    company has no MoneyTransferSummary row yet); `auto_*` carries
    the aggregate from the employee transfer log so the React
    editor can show a "reset to auto" affordance and flag
    overridden cells visually."""
    company: str
    saved_amount: float
    saved_fees: float
    saved_federal_tax: float
    saved_commission: float
    auto_amount: float
    auto_fees: float
    auto_federal_tax: float
    auto_commission: float
    auto_count: int
    saved_debit_card: float = 0.0
    saved_payouts: float = 0.0
    auto_debit_card: float = 0.0
    auto_payouts: float = 0.0
    auto_payout_count: int = 0

    @property
    def saved_total(self) -> float:
        return (
            float(self.saved_amount or 0)
            + float(self.saved_fees or 0)
            + float(self.saved_federal_tax or 0)
            + float(self.saved_commission or 0)
            - float(self.saved_debit_card or 0)
            - float(self.saved_payouts or 0)
        )

    @property
    def auto_total(self) -> float:
        return (
            float(self.auto_amount or 0)
            + float(self.auto_fees or 0)
            + float(self.auto_federal_tax or 0)
            + float(self.auto_commission or 0)
            - float(self.auto_debit_card or 0)
            - float(self.auto_payouts or 0)
        )


# Services a transfer provider handles besides transfers. key → label.
# The key is what `msb_mt_service.service` stores; the order is the
# order of the tabs in the Services box.
SERVICE_KINDS: dict[str, str] = {
    "bill_payment": "Bill payments",
    "top_up":       "Top-ups",
    "recharge":     "Recharges",
    # Money orders sold for a company. Per company like the others
    # (amount + fee), so they count in the company's total. Only the
    # companies that sell them (`store_money_order_companies`) are
    # listed on the tab; older days keep their `money_order` line
    # items and `money_order_fees` field (INVARIANTS.md "Services").
    "money_order":  "Money orders",
}


@dataclass
class ServiceRow:
    """One company's saved amount + fee for one service on one day.
    Used for both the read payload and the write payload."""
    company: str
    service: str
    amount: float
    fees: float
    # How many were sold (money orders). Not part of any total.
    count: int | None = None

    @property
    def total(self) -> float:
        return float(self.amount or 0) + float(self.fees or 0)


@dataclass
class MTBreakdown:
    """Full per-day breakdown — transfer rows, saved service rows, and
    grand-total properties for both saved and auto views."""
    rows: list[MTRow]
    services: list[ServiceRow] = field(default_factory=list)
    # Active companies that sell money orders, in roster order.
    money_order_companies: list[str] = field(default_factory=list)
    # Per service tab: the active companies that handle it, in roster
    # order (`store_service_companies`). Display only.
    service_companies: dict[str, list[str]] = field(default_factory=dict)

    @property
    def saved_total(self) -> float:
        return (sum(r.saved_total for r in self.rows)
                + sum(s.total for s in self.services))

    @property
    def auto_total(self) -> float:
        return sum(r.auto_total for r in self.rows)


def read_mt_breakdown(
    db: Session, store_id: int, report_date: date,
) -> MTBreakdown:
    """Per-company breakdown for one (store, date). One row per
    active company in the store config, plus any "unknown"
    companies that have either a saved row OR transfers logged
    against them under that name (carry-over from a deleted
    company entry). Unknowns sort alphabetically after the
    configured list."""
    from api.Modules.DailyBook.Models import MoneyTransferSummary

    auto_summary = summarize_transfers_for_day(db, store_id, report_date)
    auto_by_co = {row.company: row for row in auto_summary.by_company}

    saved_rows = (
        db.query(MoneyTransferSummary)
          .filter_by(store_id=int(store_id), report_date=report_date)
          .all()
    )
    saved_by_co = {r.company: r for r in saved_rows}

    # Union of configured companies + every company we have data
    # for (saved or auto). Preserve configured order; trailing
    # extras alphabetical.
    configured = list(auto_summary.companies)
    # Coerce dict keys to ``str`` — ``saved_by_co`` may be keyed
    # off Column[str] values; mypy can't see SQLAlchemy's runtime
    # equality semantics, but ``str(col)`` round-trips cleanly.
    services = _read_services(db, store_id, report_date)
    saved_keys: set[str] = {str(k) for k in saved_by_co.keys()}
    saved_keys |= {s.company for s in services}
    auto_keys:  set[str] = {str(k) for k in auto_by_co.keys()}
    extras = sorted(
        {c for c in (saved_keys | auto_keys) if c not in configured},
        key=str.lower,
    )
    company_order = configured + extras

    rows: list[MTRow] = []
    for co in company_order:
        saved = saved_by_co.get(co)  # type: ignore[call-overload]
        auto = auto_by_co.get(co)
        rows.append(MTRow(
            company=co,
            saved_amount=float(saved.amount or 0) if saved else 0.0,
            saved_fees=float(saved.fees or 0) if saved else 0.0,
            saved_federal_tax=float(saved.federal_tax or 0) if saved else 0.0,
            saved_commission=float(saved.commission or 0) if saved else 0.0,
            auto_amount=float(auto.amount) if auto else 0.0,
            auto_fees=float(auto.fees) if auto else 0.0,
            auto_federal_tax=float(auto.federal_tax) if auto else 0.0,
            auto_commission=float(auto.commission) if auto else 0.0,
            auto_count=int(auto.count) if auto else 0,
            saved_debit_card=float(saved.debit_card or 0) if saved else 0.0,
            saved_payouts=float(saved.payouts or 0) if saved else 0.0,
            auto_debit_card=float(auto.debit_card) if auto else 0.0,
            auto_payouts=float(auto.payouts) if auto else 0.0,
            auto_payout_count=int(auto.payout_count) if auto else 0,
        ))
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Services import (
        COMPANY_SERVICES, store_money_order_companies, store_service_companies,
    )

    store = db.get(Store, int(store_id))
    return MTBreakdown(
        rows=rows, services=services,
        money_order_companies=store_money_order_companies(store),
        service_companies={
            svc: store_service_companies(store, svc)
            for svc in (*COMPANY_SERVICES, "money_order")
        },
    )


def _read_services(
    db: Session, store_id: int, report_date: date,
) -> list[ServiceRow]:
    from api.Modules.DailyBook.Models import MoneyServiceSummary

    order = list(SERVICE_KINDS)
    saved = (
        db.query(MoneyServiceSummary)
          .filter_by(store_id=int(store_id), report_date=report_date)
          .all()
    )
    rows = [
        ServiceRow(company=str(r.company), service=str(r.service),
                   amount=float(r.amount or 0), fees=float(r.fees or 0),
                   count=int(r.item_count) if r.item_count else None)
        for r in saved
    ]
    rows.sort(key=lambda r: (
        order.index(r.service) if r.service in order else len(order),
        r.company.lower(),
    ))
    return rows


@dataclass
class MTWriteRow:
    """Caller's per-company write payload. Pydantic schema mirrors
    this shape 1:1 — keep them in sync if you add a column to
    MoneyTransferSummary."""
    company: str
    amount: float
    fees: float
    federal_tax: float
    commission: float
    # Off the company's total: paid by debit card / paid out in cash.
    # Default 0 so a caller that predates them (the Intermex import)
    # keeps working unchanged.
    debit_card: float = 0.0
    payouts: float = 0.0


class UnknownServiceError(ValueError):
    """A service key outside SERVICE_KINDS. The request schema already
    refuses these (422); this guards direct Service callers."""


class MTRowError(ValueError):
    """A company row that can't be right: a negative debit card or
    payout figure, or more paid by debit card than the company's
    sends brought in. The controller maps it to 422."""


def _check_row(row: MTWriteRow) -> None:
    debit = float(row.debit_card or 0)
    payouts = float(row.payouts or 0)
    if debit < 0 or payouts < 0:
        raise MTRowError(
            f"{row.company}: debit card and payouts can't be negative."
        )
    collected = (float(row.amount or 0) + float(row.fees or 0)
                 + float(row.federal_tax or 0))
    # Half a cent of slack for float sums typed by hand.
    if debit > collected + 0.005:
        raise MTRowError(
            f"{row.company}: debit card (${debit:,.2f}) is more than the "
            f"amount + fees + federal tax (${collected:,.2f}). Debit card "
            "is the part of those sends paid by card."
        )


def replace_mt_breakdown(
    db: Session, *, store_id: int, report_date: date,
    rows: list[MTWriteRow],
    services: list[ServiceRow] | None = None,
) -> float:
    """Bulk-replace the per-company breakdown for (store, date).

    Returns the new grand total (which has also been written into
    `DailyReport.money_transfer` so the receipts tab stays in
    sync). Caller commits.

    Locked-day guard mirrors `update_daily_report`: a write to a
    locked report raises `DailyReportLockedError` — the route
    surface translates that to HTTP 403.

    Empty `rows` is valid (clears every saved row for the day +
    sets `money_transfer` to 0).
    """
    from api.Modules.DailyBook.Models import (
        MoneyServiceSummary, MoneyTransferSummary,
    )

    for svc in services or []:
        if svc.service not in SERVICE_KINDS:
            raise UnknownServiceError(f"Unknown service: {svc.service!r}")
    for r in rows:
        _check_row(r)

    report = ensure_daily_report(db, store_id, report_date)
    if report.locked_at is not None:
        raise DailyReportLockedError(
            "Daily report is locked — unlock it before editing.",
        )

    # Bulk-replace: drop every existing row for the day, then
    # insert the new ones. Cheaper + simpler than a per-row upsert
    # given each store has ≤10 companies in practice.
    (
        db.query(MoneyTransferSummary)
          .filter_by(store_id=int(store_id), report_date=report_date)
          .delete(synchronize_session=False)
    )

    grand_total = 0.0
    for row in rows:
        co = (row.company or "").strip()
        if not co:
            continue
        amt = float(row.amount or 0)
        fees = float(row.fees or 0)
        tax = float(row.federal_tax or 0)
        comm = float(row.commission or 0)
        debit = float(row.debit_card or 0)
        paid_out = float(row.payouts or 0)
        # Skip all-zero rows so we don't bloat the table for
        # companies the cashier left untouched. Not "total == 0": a
        # day of only debit card sends nets to zero cash and must
        # still be stored.
        if not any((amt, fees, tax, comm, debit, paid_out)):
            continue
        db.add(MoneyTransferSummary(
            store_id=int(store_id), report_date=report_date,
            company=co, amount=amt, fees=fees,
            federal_tax=tax, commission=comm,
            # NULL, not 0, when unused: the row reads exactly like
            # one saved before these columns existed.
            debit_card_cents=to_cents(debit) or None,
            payouts_cents=to_cents(paid_out) or None,
        ))
        grand_total += amt + fees + tax + comm - debit - paid_out

    if services is not None:
        (
            db.query(MoneyServiceSummary)
              .filter_by(store_id=int(store_id), report_date=report_date)
              .delete(synchronize_session=False)
        )
        merged: dict[tuple[str, str], tuple[float, float, int]] = {}
        for svc in services:
            co = (svc.company or "").strip()
            amt, fees = float(svc.amount or 0), float(svc.fees or 0)
            count = int(svc.count or 0)
            if not co or (amt == 0 and fees == 0 and count == 0):
                continue
            prev = merged.get((co, svc.service), (0.0, 0.0, 0))
            merged[(co, svc.service)] = (
                prev[0] + amt, prev[1] + fees, prev[2] + count,
            )
        for (co, kind), (amt, fees, count) in merged.items():
            db.add(MoneyServiceSummary(
                store_id=int(store_id), report_date=report_date,
                company=co, service=kind, amount=amt, fees=fees,
                # NULL, not 0, when not counted — reads like a row
                # saved before the count existed.
                item_count=count or None,
            ))
    db.flush()
    # Services count in the day's total whether or not this call
    # replaced them — a transfers-only caller must not drop them.
    grand_total += sum(
        s.total for s in _read_services(db, store_id, report_date)
    )

    # Mirror the grand total into the daily report so the receipts
    # tab + total_receipts both pick it up. Keep the existing
    # value if the caller passed zero rows — that way "clear the
    # breakdown" doesn't accidentally wipe a manually-typed
    # money_transfer field.
    if rows or services is not None:
        report.money_transfer = float(grand_total)
        # money_transfer feeds total_receipts, so the derived
        # over_short reconciliation has to be refreshed with it (and
        # the stored opening cash, for a day this call created).
        report.updated_at = utc_now()
        refresh_carry(db, store_id, report_date)
    db.flush()
    return float(grand_total)

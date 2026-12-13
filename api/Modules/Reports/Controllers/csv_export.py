"""CSV export endpoints for the Reports module.

Registry-driven so adding a new report is a single-line entry.
Each row pairs a Service function with the columns + row formatter
needed to emit a CSV. Routes are registered on the same
`router` exported from `api.Modules.Reports.Controllers`, so they
mount at `/api/v2/reports/<slug>.csv`.

Auth + scope:
  * Caller authenticates via Bearer JWT (`Depends(get_principal)`).
  * `store_ids` is taken from the query string (same as the JSON
    drilldown). We verify the caller has access to every requested
    store — admins + employees are pinned to their own store;
    owners get every store under their umbrella; superadmins can
    request any.
  * The Flask side used to read the role from the Flask cookie
    session, which was empty in production (the SPA auths via
    JWT, not cookie), so downloads silently returned empty CSVs.
    This route fixes that bug by relying on the JWT.

The platform (superadmin) reports and their CSVs were removed
(owner, 2026-12-04: the superadmin's Reports keeps the audit log
only).
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any, Callable

from fastapi import Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from api.Core.Clock import resolve_period, store_local_today
from api.Core.Csv import safe_row
from api.Core.Database import get_db
from api.Core.StoreScope import authorize_store_ids
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Reports.Services import (
    ach_volume, bank_charges_by_account, bank_rule_audit,
    bank_txn_breakdown, by_destination_country, cancelled_transfers,
    cashier_productivity, check_deposits, daily_drops,
    employee_activity, fees_vs_tax, high_value_transfers,
    journal_entries, transfers_dump,
    new_vs_returning, period_comparison,
    returned_check_status, sales_by_company, sales_by_employee,
    sales_by_service, top_customers, top_recipients,
)


# ── Period parsing (mirrors the JSON drilldown's parse_period) ──


def _parse_period(
    args: dict[str, str | None], *, today: date | None = None,
) -> tuple[date, date, str]:
    """``today`` anchors the defaults: store exports pass the store's
    calendar day; the platform-wide superadmin exports leave it
    unset and keep the server's UTC day."""
    d_from, d_to = resolve_period(
        args.get("from_"), args.get("to"), today=today or date.today(),
    )
    label = f"{d_from.strftime('%b %d, %Y')} – {d_to.strftime('%b %d, %Y')}"
    return d_from, d_to, label


def _parse_compare_dates(args: dict[str, str | None]) -> dict[str, date | None]:
    def _parse(name: str) -> date | None:
        raw = (args.get(name) or "").strip()
        if not raw:
            return None
        try:
            return datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            return None
    return {"compare_from": _parse("compare_from"),
            "compare_to":   _parse("compare_to")}


def _parse_threshold(args: dict[str, str | None], default: float = 1000.0) -> float:
    try:
        v = float(args.get("threshold") or default)
    except (ValueError, TypeError):
        v = default
    return max(0.0, v)


# ── CSV emit helpers ────────────────────────────────────────


def _csv_response(buf: io.StringIO, fname: str) -> Response:
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


def _emit_csv(
    *, rows: list[Any], totals: Any,
    columns: list[str] | Callable[[Any], list[str]],
    row_fn: Callable[[Any], list],
    totals_fn: Callable[[Any], list] | None,
    fname_prefix: str, d_from: date, d_to: date,
) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = columns(totals) if callable(columns) else columns
    w.writerow(safe_row(cols))
    for r in rows:
        # A row_fn may return several lines (a day and its entries).
        out = row_fn(r)
        for line in (out if out and isinstance(out[0], (list, tuple))
                     else [out]):
            w.writerow(safe_row(line))
    if totals_fn is not None:
        result = totals_fn(totals)
        totals_rows = (
            result if result and isinstance(result[0], (list, tuple))
            else [result]
        )
        if totals_rows:
            w.writerow([])
            for trow in totals_rows:
                w.writerow(safe_row(trow))
    fname = f"{fname_prefix}_{d_from.isoformat()}_{d_to.isoformat()}.csv"
    return _csv_response(buf, fname)


# ── Store-scope registry ────────────────────────────────────


def _spec(
    *, service, columns, row_fn, totals_fn=None, fname_prefix=None,
    extra_args_fn=None,
):
    """Single registry row. ``extra_args_fn`` receives the query-arg
    dict and returns extra kwargs to forward to the service."""
    return {
        "service": service, "columns": columns, "row_fn": row_fn,
        "totals_fn": totals_fn, "fname_prefix": fname_prefix,
        "extra_args_fn": extra_args_fn,
    }


_ENTRY_COLUMNS = ['Time', 'Store', 'Note', 'Amount']


def _day_with_entries(r: dict[str, Any]) -> list[list[Any]]:
    """Drops and check deposits: the day's line (date, count, total),
    then one line per entry under it, so the file reads against the
    bank statement the way the opened day does on screen."""
    day = r['date'].isoformat()
    lines: list[list[Any]] = [[day, r['count'], f"{r['amount']:.2f}", '', '', '', '']]
    for e in r.get('entries', []):
        note = e['note']
        if e.get('from_hold'):
            note = f"From checks on hold · {note}" if note else "From checks on hold"
        lines.append([day, '', '', e['time'] or '', e['store_name'],
                      note, f"{e['amount']:.2f}"])
    return lines


_STORE_REGISTRY: dict[str, dict] = {
    "sales-by-company": _spec(
        service=sales_by_company,
        columns=['Company', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['company'], r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
        totals_fn=lambda t: ['TOTAL', t['count'], f"{t['sent']:.2f}", f"{t['fees']:.2f}", f"{t['tax']:.2f}", ''],
    ),
    "sales-by-service-type": _spec(
        service=sales_by_service,
        columns=['Service Type', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['service_type'], r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
        totals_fn=lambda t: ['TOTAL', t['count'], f"{t['sent']:.2f}", f"{t['fees']:.2f}", f"{t['tax']:.2f}", ''],
    ),
    "sales-by-employee": _spec(
        service=sales_by_employee,
        columns=['Employee', 'Username', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['employee'], r['username'], r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
        totals_fn=lambda t: ['TOTAL', '', t['count'], f"{t['sent']:.2f}", f"{t['fees']:.2f}", f"{t['tax']:.2f}", ''],
    ),
    "cashier-productivity": _spec(
        service=cashier_productivity,
        columns=['Cashier', 'Active', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['cashier'], 'yes' if r['is_active'] else 'no', r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
        totals_fn=lambda t: ['TOTAL', '', t['count'], f"{t['sent']:.2f}", f"{t['fees']:.2f}", f"{t['tax']:.2f}", ''],
    ),
    "top-customers": _spec(
        service=top_customers,
        columns=['Customer', 'Phone', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['customer'], r['phone'], r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
    ),
    "top-senders": _spec(
        service=lambda db, store_ids, d_from, d_to, **_: top_customers(db, store_ids, d_from, d_to, sort_by='count'),
        columns=['Customer', 'Phone', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['customer'], r['phone'], r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
    ),
    "top-recipients": _spec(
        service=top_recipients,
        columns=['Recipient', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['recipient'], r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
    ),
    "by-destination-country": _spec(
        service=by_destination_country,
        columns=['Country', 'Count', 'Total Sent', 'Total Fees', 'Federal Tax', 'Avg Transfer'],
        row_fn=lambda r: [r['country'], r['count'], f"{r['sent']:.2f}", f"{r['fees']:.2f}", f"{r['tax']:.2f}", f"{r['avg']:.2f}"],
        totals_fn=lambda t: ['TOTAL', t['count'], f"{t['sent']:.2f}", f"{t['fees']:.2f}", f"{t['tax']:.2f}", ''],
    ),
    "new-vs-returning": _spec(
        service=new_vs_returning,
        columns=['Bucket', 'Customers', 'Transfers', 'Total Sent'],
        row_fn=lambda r: [r['bucket'], r['customers'], r['txns'], f"{r['sent']:.2f}"],
        totals_fn=lambda t: ['TOTAL', t['customers'], t['txns'], f"{t['sent']:.2f}"],
    ),
    "returned-check-status": _spec(
        service=returned_check_status,
        columns=['Status', 'Count', 'Amount', 'Recovered'],
        row_fn=lambda r: [r['status'], r['count'], f"{r['amount']:.2f}", f"{r['recovered']:.2f}"],
        totals_fn=lambda t: [['TOTAL', t['count'], f"{t['amount']:.2f}", f"{t['recovered']:.2f}"], ['NET G/L', '', '', f"{t['net_gl']:.2f}"]],
        fname_prefix='returned-checks',
    ),
    "bank-transactions-breakdown": _spec(
        service=bank_txn_breakdown,
        columns=['Category', 'Count', 'Signed Amount', 'Absolute Amount'],
        row_fn=lambda r: [r['label'], r['count'], f"{r['signed']:.2f}", f"{r['amount']:.2f}"],
        fname_prefix='bank-txn-breakdown',
    ),
    "daily-drops": _spec(
        service=daily_drops,
        columns=['Date', 'Drop Count', 'Total Dropped', *_ENTRY_COLUMNS],
        row_fn=_day_with_entries,
        totals_fn=lambda t: ['TOTAL', t['count'], f"{t['amount']:.2f}"],
    ),
    "check-deposits": _spec(
        service=check_deposits,
        columns=['Date', 'Deposit Count', 'Total Deposited', *_ENTRY_COLUMNS],
        row_fn=_day_with_entries,
        totals_fn=lambda t: ['TOTAL', t['count'], f"{t['amount']:.2f}"],
    ),
    "high-value-transfers": _spec(
        service=high_value_transfers,
        columns=['Date', 'Sender', 'Recipient', 'Country', 'Company', 'Send Amount', 'Fee', 'Federal Tax', 'Confirm #'],
        row_fn=lambda r: [r['send_date'].isoformat(), r['sender_name'], r['recipient_name'], r['country'], r['company'], f"{r['amount']:.2f}", f"{r['fee']:.2f}", f"{r['tax']:.2f}", r['confirm']],
        extra_args_fn=lambda args: {'threshold': _parse_threshold(args)},
    ),
    "employee-activity": _spec(
        service=employee_activity,
        columns=['Employee', 'Username', 'Active Transfers', 'Total Sent', 'Cancelled / Rejected', 'Last Activity'],
        row_fn=lambda r: [r['employee'], r['username'], r['count'], f"{r['sent']:.2f}", r['cancels'], r['last_activity'].isoformat() if r['last_activity'] else ''],
    ),
    "bank-rule-audit": _spec(
        service=bank_rule_audit,
        columns=['Rule', 'Match', 'Target', 'Matched Count', 'Total Amount'],
        row_fn=lambda r: [r['label'], r['match'], r['target'], r['count'], f"{r['amount']:.2f}"],
    ),
    "cancelled-transfers": _spec(
        service=cancelled_transfers,
        columns=['Date', 'Sender', 'Recipient', 'Country', 'Company', 'Status', 'Send Amount', 'Notes', 'Confirm #'],
        row_fn=lambda r: [r['send_date'].isoformat(), r['sender_name'], r['recipient_name'], r['country'], r['company'], r['status'], f"{r['amount']:.2f}", r['status_notes'], r['confirm']],
    ),
    "transfers": _spec(
        service=transfers_dump,
        columns=['Date', 'Sender', 'Recipient', 'Country', 'Company', 'Service', 'Send Amount', 'Fee', 'Federal Tax', 'Total Collected', 'Status', 'Confirm #'],
        row_fn=lambda r: [r['send_date'].isoformat(), r['sender_name'], r['recipient_name'], r['country'], r['company'], r['service_type'], f"{r['send_amount']:.2f}", f"{r['fee']:.2f}", f"{r['federal_tax']:.2f}", f"{r['total_collected']:.2f}", r['status'], r['confirm']],
        totals_fn=lambda t: ['TOTAL', '', '', '', '', t['count'], f"{t['sent']:.2f}", f"{t['fees']:.2f}", f"{t['tax']:.2f}", '', '', ''],
    ),
    "journal-entries": _spec(
        service=journal_entries,
        columns=['Date', 'Account', 'Debit', 'Credit', 'Memo'],
        row_fn=lambda r: [r['date'].isoformat(), r['account'], f"{r['debit']:.2f}" if r['debit'] else '', f"{r['credit']:.2f}" if r['credit'] else '', r['memo']],
        totals_fn=lambda t: ['TOTAL', '', f"{t['debits']:.2f}", f"{t['credits']:.2f}", f"{t['days']} day(s)"],
    ),
    "ach-volume": _spec(
        service=ach_volume,
        columns=['Company', 'Batch Count', 'Total ACH', 'Avg / Batch'],
        row_fn=lambda r: [r['company'], r['count'], f"{r['amount']:.2f}", f"{r['avg']:.2f}"],
        totals_fn=lambda t: ['TOTAL', t['count'], f"{t['amount']:.2f}", ''],
    ),
    "bank-charges-by-account": _spec(
        service=bank_charges_by_account,
        columns=['Account', 'Last 4', 'Charge Count', 'Total Charges', 'Avg / Charge'],
        row_fn=lambda r: [r['account'], r['last4'], r['count'], f"{r['amount']:.2f}", f"{r['avg']:.2f}"],
    ),
    "period-comparison": _spec(
        service=period_comparison,
        columns=lambda t: ['Metric', t['current_label'], t['prior_label'], 'Delta', '% Change'],
        row_fn=lambda r: [r['label'], f"{r['current']:.2f}" if r['is_money'] else f"{int(r['current'])}", f"{r['prior']:.2f}" if r['is_money'] else f"{int(r['prior'])}", f"{r['delta']:.2f}" if r['is_money'] else f"{int(r['delta'])}", f"{r['pct']:+.1f}%"],
        extra_args_fn=lambda args: _parse_compare_dates(args),
    ),
    "fees-vs-tax": _spec(
        service=fees_vs_tax,
        columns=['Line', 'Amount'],
        row_fn=lambda r: [r['label'], f"{r['amount']:.2f}"],
        totals_fn=lambda t: ['Tax / Fee Ratio', f"{t['ratio']:.2f}"],
    ),
}


# ── Public dispatcher ───────────────────────────────────────


def store_csv_export(
    slug: str,
    *,
    from_: str | None,
    to: str | None,
    store_ids_raw: str,
    threshold: str | None,
    compare_from: str | None,
    compare_to: str | None,
    db: Session,
    claims: dict[str, Any],
) -> Response:
    """Dispatcher used by the FastAPI route. Splits out so tests
    can reach it without spinning up the full ASGI stack."""
    spec = _STORE_REGISTRY.get(slug)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown report '{slug}'.")
    try:
        requested = [int(s.strip()) for s in (store_ids_raw or "").split(",") if s.strip()]
    except ValueError:
        raise HTTPException(status_code=422, detail="store_ids must be comma-separated integers.")
    # Empty ``store_ids`` resolves to the caller's own scope
    # (admin/employee → their store, owner → their umbrella) —
    # the Data Export page relies on this. Superadmin must still
    # name stores explicitly for store-scope reports.
    store_ids = authorize_store_ids(db, claims, requested)
    if not store_ids:
        raise HTTPException(status_code=422, detail="store_ids must include at least one ID.")

    args = {
        "from_": from_, "to": to,
        "threshold": threshold,
        "compare_from": compare_from, "compare_to": compare_to,
    }
    d_from, d_to, _ = _parse_period(
        args, today=store_local_today(db, store_ids[0]),
    )
    extra_kwargs = spec["extra_args_fn"](args) if spec["extra_args_fn"] else {}
    rows, totals = spec["service"](db, store_ids, d_from, d_to, **extra_kwargs)
    return _emit_csv(
        rows=rows, totals=totals,
        columns=spec["columns"], row_fn=spec["row_fn"],
        totals_fn=spec["totals_fn"],
        fname_prefix=spec["fname_prefix"] or slug,
        d_from=d_from, d_to=d_to,
    )


def register(router) -> None:
    """Attach the store-scope CSV route onto the Reports router."""

    @router.get("/{slug}.csv", response_class=Response)
    def csv_export(
        slug: str,
        from_: str | None = Query(None, alias="from"),
        to: str | None = Query(None),
        store_ids: str = Query(""),
        threshold: str | None = Query(None),
        compare_from: str | None = Query(None),
        compare_to: str | None = Query(None),
        db: Session = Depends(get_db),
        claims: dict[str, Any] = Depends(get_principal),
    ) -> Response:
        return store_csv_export(
            slug,
            from_=from_, to=to,
            store_ids_raw=store_ids,
            threshold=threshold,
            compare_from=compare_from, compare_to=compare_to,
            db=db, claims=claims,
        )

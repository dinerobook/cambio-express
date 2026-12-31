"""Test helpers: one register's close on a day, and what a day holds.

Nobody types a register close (the routes went 2026-12-25): the
register's files make them (``PosImport.Services.ingest``). A test
that needs one books it through the same service call.
"""
from datetime import date

from tests._app import db, db_session


def book_close(store_id: int, day: str, **over) -> None:
    from api.Modules.DayClose.Services import upsert_register_close
    body = {
        "register_label": "Register 1", "shift_label": "",
        "gross_sales": 1000.0, "sales_tax": 80.0,
        "cash_total": 400.0, "card_total": 650.0, "other_total": 0.0,
        **over,
    }
    with db_session():
        upsert_register_close(
            db.session, store_id, date.fromisoformat(day),
            created_by=None, **body,
        )
        db.session.commit()


def day_closes(store_id: int, day: str) -> dict:
    """What the books hold for a day, in dollars: its register closes
    with their department lines, and the day's total per department."""
    from api.Modules.DayClose.Models import RegisterClose
    from api.Modules.DayClose.Services import department_totals
    on = date.fromisoformat(day)
    with db_session():
        closes = db.session.query(RegisterClose).filter_by(
            store_id=store_id, report_date=on,
        ).order_by(RegisterClose.register_label, RegisterClose.shift_label).all()
        return {
            "closes": [{
                "id": c.id, "register_label": c.register_label,
                "source": c.source, "gross_sales": c.gross_sales,
                "sales_tax": c.sales_tax, "cash_total": c.cash_total,
                "card_total": c.card_total,
                "department_sales": {
                    line.department.name: line.amount
                    for line in c.department_sales
                },
            } for c in closes],
            "gross_sales": round(sum(c.gross_sales for c in closes), 2),
            "sales_tax": round(sum(c.sales_tax for c in closes), 2),
            "cash_total": round(sum(c.cash_total for c in closes), 2),
            "department_totals": {
                t.department.name: t.amount_cents / 100.0
                for t in department_totals(db.session, store_id, on)
            },
        }


def tender_variance_cents(close) -> int:
    """What was paid less what was sold and its tax: 0 when a day's
    transactions are read right."""
    return (
        close.cash_total_cents + close.card_total_cents
        + close.other_total_cents
        - close.gross_sales_cents - close.sales_tax_cents
    )

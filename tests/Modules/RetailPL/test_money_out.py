"""What money paid out does to the books (owner, 2026-12-23: "Check cash
OUT mein hi jata ha aur Check cash fees IN mein").

The type and "Negative department" decide. A coupon or a
bottle refund is the store's own money and comes off its sales. A check
cashed comes back from the bank: Out on the Daily book, nothing on the
P&L.
"""
from __future__ import annotations

import pytest

from api.Modules.DayClose.Services import create_department
from api.Modules.DayClose.Services.department_guess import suggest
from api.Modules.DayClose.Services.department_types import list_types
from api.Modules.StoreBook.Services import column_totals
from tests._place_department import place_department
from tests._app import db, db_session
from tests.Modules.RetailPL.test_commission_history import (
    DAY, OCT, _register, _settled,
)
from tests.Modules.RetailPL.test_retail_pl import _pl, _store


def _said(sid, name, way, code):
    """The department as the form saves it, and In or Out for it on the
    Chart of accounts."""
    said = suggest(name, list_types(db.session))
    assert said.negative is (way == "out"), name
    dept = create_department(
        db.session, sid, name=name, type_group=said.type_group,
        is_taxable=False, is_negative_sales=said.negative,
        commission_rate=said.commission_rate, pos_codes=[code], answered=True,
    )
    if said.type_group != "merchandise":
        place_department(db.session, sid, dept, way, user_id=None)
    db.session.commit()


@pytest.mark.parametrize("name, way, cents, sales", [
    ("COUPONS", "out", -2_000, 98_000),
    ("BOTTLE REFUND", "out", -2_000, 98_000),
    ("CHECK CASH", "out", -50_000, 100_000),
    ("CHEQUE CASHING", "out", -50_000, 100_000),
    ("LOTTERY PAID OUT", "out", -50_000, 100_000),
    ("MONEY ORDER", "in", 50_000, 100_000),
    ("CHECK CASH FEE", "in", 1_000, 101_000),
])
def test_what_in_and_out_do_to_the_sales(name, way, cents, sales):
    with db_session():
        sid = _store("out-" + name.lower().replace(" ", "-"))
        _said(sid, "GROCERY", "in", "1")
        _said(sid, name, way, "2")
        _settled(sid)
        entry = _register(sid, DAY, {"1": (100_000, 0), "2": (cents, 0)})
        totals = column_totals(entry)
        pl = _pl(sid, *OCT)
    # The whole figure is on the Daily book, on the side the person said.
    if way == "out":
        assert (totals["sales"], totals["tenders"]) == (100_000, -cents)
    else:
        assert (totals["sales"], totals["tenders"]) == (100_000 + cents, 0)
    assert pl.sales_cents == sales
    assert pl.net_profit_cents == sales

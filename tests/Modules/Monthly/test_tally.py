"""The month-end tally (`Services/tally.py`): the money counted against
the P&L. Made-up months where the right answer is known: random ones
where every dollar has both sides tally to the cent, and each mistake
planted in one is named with its exact amount."""
import random
from datetime import date, datetime, time, timedelta

import pytest

from tests._app import db, db_session
from tests.Modules.Monthly.test_tally_sides import _match
from tests.Modules.Monthly.test_transactions_ledger import _account, _bank

Y, M = 2026, 11
START, END = date(2026, 11, 1), date(2026, 11, 30)
EVE = START - timedelta(days=1)
TODAY = date(2026, 12, 20)


class World:
    """A store whose cash and bank are kept by hand beside the app."""

    def __init__(self, sid, cash=500_000, bank=2_000_000):
        self.sid, self.cash, self.bank = sid, cash, bank
        self.acct = _account(sid)
        self.balance(EVE, bank)
        self.close(EVE, cash, first=cash)

    def balance(self, day, cents):
        from api.Modules.BankSync.Models import BankDailyBalance
        with db_session():
            db.session.add(BankDailyBalance(
                store_id=self.sid, stripe_bank_account_id=self.acct, balance_date=day,
                balance_cents=cents, as_of=datetime.combine(day, time(23))))
            db.session.commit()

    def close(self, day, safe, first=None, **cents):
        """A day of the book, closed with the cash really there."""
        from api.Modules.DailyBook.Models import DailyReport
        from api.Modules.DailyBook.Services.reports import refresh_carry
        with db_session():
            r = db.session.query(DailyReport).filter_by(
                store_id=self.sid, report_date=day).first()
            if r is None:
                r = DailyReport(store_id=self.sid, report_date=day)
                db.session.add(r)
            for k, v in cents.items():
                setattr(r, f"{k}_cents", v)
            if first is not None:
                r.forward_balance_cents = first
            r.safe_balance_cents = safe
            db.session.flush()
            refresh_carry(db.session, self.sid, day)
            db.session.commit()

    def entry(self, day, kind, cents, **kw):
        from api.Modules.DailyBook.Models import DailyLineItem
        from api.Modules.DailyBook.Services import LINE_ITEM_KINDS
        from api.Modules.DailyBook.Services.line_items import recompute_line_items_total
        with db_session():
            i = DailyLineItem(store_id=self.sid, report_date=day, kind=kind,
                              amount_cents=cents, **kw)
            db.session.add(i)
            db.session.flush()
            recompute_line_items_total(db.session, self.sid, day, kind=kind,
                                       daily_report_field=LINE_ITEM_KINDS[kind][0])
            db.session.commit()
            return i.id

    def row(self, day, cents, slug="", desc="X", entry=None, **kw):
        if day <= END:
            self.bank += cents
        t = _bank(self.sid, self.acct, cents, datetime.combine(day, time(12)), slug, desc, **kw)
        if entry:
            _match(self.sid, t, entry)
        return t

    def tally(self, today=TODAY):
        from api.Modules.Monthly.Services.tally import tally_month
        with db_session():
            return tally_month(db.session, self.sid, Y, M, today=today)


def _reasons(t):
    out = {}
    for r in t.reasons:
        out[r.key] = out.get(r.key, 0) + r.cents
    return out


def _places(t):
    return {p.key: (p.opening_cents, p.closing_cents) for p in t.places}


def _busy_month(w, rng):
    """Thirty days where every dollar has both of its sides."""
    late = lambda d: d + timedelta(days=rng.randrange(0, 4))  # noqa: E731
    for n in range(30):
        d = START + timedelta(days=n)
        fig = {k: rng.randrange(0, 90_000) for k in
               ("taxable_sales", "non_taxable", "sales_tax", "check_cashing_fees")}
        w.cash += sum(fig.values())
        for kind in ("cash_expense", "cash_purchase", "payroll_cash"):
            if rng.random() < 0.3:
                c = rng.randrange(1, 40_000)
                w.entry(d, kind, c)
                w.cash -= c
        if rng.random() < 0.6:
            c = rng.randrange(1, 200_000)
            w.row(late(d), c, "check_deposit", entry=w.entry(d, "check_deposit", c))
            w.cash -= c
        if rng.random() < 0.4:
            c = rng.randrange(1, 300_000)
            w.row(late(d), -c, "from_bank", entry=w.entry(d, "from_bank", c))
            w.cash += c
        for kind in ("check_expense", "check_purchase", "payroll_check"):
            if rng.random() < 0.2:
                c = rng.randrange(1, 90_000)
                w.row(late(d), -c, kind, entry=w.entry(d, kind, c))
        if rng.random() < 0.3:
            fig["cash_deposit"] = rng.randrange(1, 60_000)
            w.cash -= fig["cash_deposit"]
            w.row(late(d), fig["cash_deposit"], "cash_deposited")
        if rng.random() < 0.3:
            fig["outside_cash_drops"] = rng.randrange(1, 30_000)
        if rng.random() < 0.3:
            w.row(d, -rng.randrange(1, 9_000), rng.choice(
                ["pl_credit_card_fees", "bank_charge_230", "sales_tax_paid"]))
        # The drawer runs a little over or short: income on the P&L.
        w.cash += rng.randrange(-900, 1_500)
        w.close(d, w.cash - fig.get("outside_cash_drops", 0), **fig)
    w.row(date(2026, 11, 3), 350_000, "pl_mt_commission_in_bank")
    # October's fee the bank took in November, and November's in December.
    w.row(date(2026, 11, 2), -1_234, "pl_credit_card_fees", override=EVE)
    w.row(date(2026, 12, 2), -4_321, "pl_credit_card_fees", override=END)
    w.balance(END, w.bank)


@pytest.mark.parametrize("seed", range(6))
def test_a_month_with_both_sides_of_everything_tallies(test_store_id, seed):
    w = World(test_store_id)
    _busy_month(w, random.Random(seed))
    t = w.tally()
    assert (t.reasons, t.unknown) == ([], [])
    assert (t.gap_cents, t.unexplained_cents, t.tallies, t.final) == (0, 0, True, True)
    assert _places(t)["cash"] == (500_000, w.cash)
    assert _places(t)["bank"] == (2_000_000, w.bank)
    assert t.net_profit_cents != 0


def _plant(w):
    """Mistakes and money the P&L does not know: name -> cents."""
    d = date(2026, 11, 12)
    w.row(d, -40_000, desc="WITHDRAWAL")
    w.row(d, -1_111, "ignore")
    w.row(d, 2_222, "internal_transfer")
    w.entry(d, "other_cash_out", 5_005, note="No idea")
    w.cash -= 5_005
    return {"needs_answer": -40_000, "ignored": -1_111, "transfer_one_side": 2_222,
            "other_cash_out": -5_005}


@pytest.mark.parametrize("seed", range(3))
def test_each_planted_mistake_is_named_to_the_cent(test_store_id, seed):
    w = World(test_store_id)
    want = _plant(w)
    _busy_month(w, random.Random(100 + seed))
    t = w.tally()
    assert _reasons(t) == want
    assert (t.gap_cents, t.unexplained_cents, t.tallies) == (sum(want.values()), 0, False)
    # Largest first, each with its bank row or its note.
    assert t.reasons[0].key == "needs_answer" and t.reasons[0].transaction_id
    assert [r.text for r in t.reasons if r.key == "other_cash_out"] == ["No idea"]


def test_a_figure_typed_on_the_pl_has_no_money_behind_it(test_store_id):
    w = World(test_store_id)
    w.close(END, w.cash)
    w.balance(END, w.bank)
    assert w.tally().tallies is True
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=test_store_id, year=Y, month=M,
            accounting_charges=250.0, profit_distributed=3000.0))
        db.session.commit()
    t = w.tally()
    assert (t.net_profit_cents, t.taken_out_cents) == (-25_000, 300_000)
    assert sorted(r.cents for r in t.reasons) == [25_000, 300_000]
    assert {r.key for r in t.reasons} == {"typed_on_pl"}
    assert t.unexplained_cents == 0


def test_cash_lent_is_still_the_stores(test_store_id):
    w = World(test_store_id)
    lent = w.entry(date(2026, 11, 5), "other_cash_out", 90_000, expects_settlement=True)
    w.entry(date(2026, 11, 9), "other_cash_in", 30_000, settles_item_id=lent)
    w.cash -= 60_000
    w.close(END, w.cash)
    w.balance(END, w.bank)
    t = w.tally()
    assert t.tallies is True, t.reasons
    assert _places(t)["lent"] == (0, 60_000)


def test_checks_on_hold_are_the_stores_until_the_bank_has_them(test_store_id):
    w = World(test_store_id)
    w.entry(date(2026, 11, 5), "check_hold", 80_000)
    w.cash -= 80_000
    w.close(END, w.cash)
    w.balance(END, w.bank)
    t = w.tally()
    assert (t.tallies, _places(t)["checks_on_hold"]) == (True, (0, 80_000))
    w.row(date(2026, 11, 20), 50_000, "held_checks_deposited")
    t = w.tally()
    assert _places(t)["checks_on_hold"] == (0, 30_000)


def _returned_check(w, face, *, txn=None, status="pending", paid=0, method_cash=True,
                    fee=0, on=date(2026, 11, 10)):
    from api.Modules.ReturnChecks.Models import ReturnCheck, ReturnCheckPayment
    with db_session():
        c = ReturnCheck(store_id=w.sid, bounced_on=on, customer_name="Ana", company_name="Co",
                        amount_cents=face, return_check_fee_cents=fee, status=status,
                        status_changed_on=None if status == "pending" else date(2026, 11, 20),
                        bank_transaction_id=txn)
        db.session.add(c)
        db.session.flush()
        if paid:
            db.session.add(ReturnCheckPayment(
                return_check_id=c.id, amount_cents=paid, paid_on=date(2026, 11, 15),
                on_daily_book=method_cash))
        db.session.commit()


def test_a_returned_check_is_owed_paid_back_or_lost(test_store_id):
    w = World(test_store_id)
    pay = date(2026, 11, 15)
    # Owed; paid back in cash with a $25 fee; paid by Zelle; written off.
    _returned_check(w, 40_000, txn=w.row(date(2026, 11, 10), -40_000, "returned_check"))
    _returned_check(w, 10_000, txn=w.row(date(2026, 11, 10), -10_000, "returned_check"),
                    status="recovered", paid=12_500, fee=2_500)
    w.entry(pay, "return_payback", 12_500)
    w.cash += 12_500
    _returned_check(w, 7_000, txn=w.row(date(2026, 11, 10), -7_000, "returned_check"),
                    status="recovered", paid=7_000, method_cash=False)
    w.row(pay, 7_000, "returned_check_paid")
    _returned_check(w, 3_000, txn=w.row(date(2026, 11, 10), -3_000, "returned_check"),
                    status="loss")
    w.close(END, w.cash)
    w.balance(END, w.bank)
    t = w.tally()
    assert (t.reasons, t.tallies) == ([], True)
    assert _places(t)["returned_checks"] == (0, 40_000)
    assert t.net_profit_cents == 2_500 - 3_000
    # One the bank's row was never found for.
    _returned_check(w, 5_500)
    t = w.tally()
    assert (_reasons(t), t.unexplained_cents) == ({"returned_not_in_bank": 5_500}, 0)


def test_a_company_is_owed_until_its_pull(test_store_id):
    from api.Modules.Batches.Models import ACHSchedule
    from api.Modules.DailyBook.Models import MoneyServiceSummary, MoneyTransferSummary
    from api.Modules.Tenancy.Models import Store
    w = World(test_store_id)
    d = date(2026, 11, 24)
    with db_session():
        for stream, parts in (("transfers", "sends,tax,fees,debit_card,payouts,bill_payment"),
                              ("money_orders", "mo_amount,mo_charge")):
            db.session.add(ACHSchedule(
                store_id=w.sid, company="Intermex", stream=stream, pull_days="1234000",
                parts=parts, starts_on=date(2026, 10, 1), tolerance_cents=0, active=True))
        db.session.add(MoneyTransferSummary(
            store_id=w.sid, report_date=d, company="Intermex", amount_cents=20_000,
            fees_cents=1_000, federal_tax_cents=200, commission_cents=300))
        for svc, amount, fee, n in (("bill_payment", 5_000, 150, None),
                                    ("money_order", 10_000, 200, 1)):
            db.session.add(MoneyServiceSummary(
                store_id=w.sid, report_date=d, company="Intermex", service=svc,
                amount_cents=amount, fees_cents=fee, item_count=n))
        db.session.get(Store, w.sid).money_order_charges = '{"Intermex": 0.3}'
        db.session.commit()
    took = 21_200 + 300 + 5_150 + 10_200
    w.cash += took
    w.close(d, w.cash, money_transfer=took)
    w.close(END, w.cash)
    w.balance(END, w.bank)
    t = w.tally()
    assert t.unknown == []
    # Owed: the transfer, the bill and the money order with its $0.30.
    assert _places(t)["companies"] == (0, -(21_200 + 5_150 + 10_030))
    assert t.net_profit_cents == 170                       # the money order's fee less $0.30
    # Commission typed as cash is in no pull and not on the P&L.
    assert (_reasons(t), t.unexplained_cents) == ({"not_in_pulls": 300}, 0)


def test_what_is_not_known_gives_no_verdict(test_store_id):
    from api.Modules.BankSync.Models import BankDailyBalance
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    w = World(test_store_id)
    w.close(END, w.cash)
    with db_session():
        db.session.query(BankDailyBalance).delete()
        db.session.add(MoneyTransferSummary(
            store_id=w.sid, report_date=END, company="Maxi", amount_cents=20_000))
        db.session.commit()
    t = w.tally()
    assert t.tallies is None
    assert {(u.key, u.text) for u in t.unknown} >= {("no_calendar", "Maxi")}
    assert any(u.key == "no_balance" for u in t.unknown)


def test_a_balance_from_another_day_is_brought_to_the_day(test_store_id):
    from api.Modules.BankSync.Models import BankDailyBalance
    w = World(test_store_id)
    w.row(date(2026, 11, 28), -700, "bank_charge_230")
    w.row(date(2026, 12, 3), -999, "bank_charge_230")
    w.close(END, w.cash)
    with db_session():
        db.session.query(BankDailyBalance).delete()
        db.session.commit()
    w.balance(date(2026, 12, 4), 2_000_000 - 700 - 999)    # the first one ever saved
    t = w.tally()
    assert _places(t)["bank"] == (2_000_000, 1_999_300)
    assert t.tallies is True


@pytest.mark.parametrize("slug", ["rec_5", "vendor_invoice"])
def test_a_shops_bill_from_the_shared_account_has_its_reason(test_store_id, slug):
    """A store with both businesses: the bill is on the Retail P&L."""
    w = World(test_store_id)
    w.row(date(Y, M, 12), -120_000, slug, "LANDLORD")
    w.close(END, w.cash)
    w.balance(END, w.bank)
    t = w.tally()
    assert (_reasons(t), t.unexplained_cents) == ({"retail_pl": -120_000}, 0)


def test_a_balance_the_rows_do_not_come_to_is_said(test_store_id):
    w = World(test_store_id)
    w.close(END, w.cash)
    w.balance(END, w.bank - 1_500)
    t = w.tally()
    assert (_reasons(t), t.unexplained_cents) == ({"balance_differs": -1_500}, 0)


def test_a_running_month_goes_up_to_the_last_counted_day(test_store_id):
    w = World(test_store_id)
    w.close(date(2026, 11, 9), w.cash)
    w.balance(date(2026, 11, 9), w.bank)
    w.row(date(2026, 11, 11), -500, "bank_charge_230")     # newer than the count
    t = w.tally(today=date(2026, 11, 12))
    assert (t.as_of, t.final, t.tallies) == (date(2026, 11, 9), False, True)
    assert t.net_profit_cents == -500


def test_nobody_counted_yet(test_store_id):
    t = World(test_store_id).tally(today=date(2026, 11, 2))
    assert (t.as_of, t.tallies, [u.key for u in t.unknown]) == (None, None, ["no_cash"])


def test_money_on_its_way_too_long_is_listed(test_store_id):
    w = World(test_store_id)
    old, new = date(2026, 11, 10), date(2026, 11, 29)
    for d in (old, new):
        w.entry(d, "from_bank", 5_000)
        w.cash += 5_000
        w.cash -= 2_000
        w.close(d, w.cash, cash_deposit=2_000)
    w.close(END, w.cash)
    w.balance(END, w.bank)
    t = w.tally()
    assert t.gap_cents == 0
    assert [(s.key, s.cents, s.day) for s in t.slow] == [
        ("from_bank", -5_000, old), ("cash_deposit", 2_000, old)]


def test_other_stores_stay_out(test_store_id):
    from api.Modules.Tenancy.Models import Store
    w = World(test_store_id)
    w.close(END, w.cash)
    w.balance(END, w.bank)
    with db_session():
        other = Store(name="Other", slug="tally-other", email="t@x.com", plan="basic")
        db.session.add(other)
        db.session.commit()
        oid = other.id
    o = _account(oid, "fcacc_other")
    _bank(oid, o, -9_999, datetime(2026, 11, 5), "")
    t = w.tally()
    assert (t.reasons, t.tallies) == ([], True)


def test_the_daily_book_is_only_read(test_store_id):
    from api.Modules.DailyBook.Models import DailyLineItem, DailyReport
    w = World(test_store_id)
    _busy_month(w, random.Random(9))

    def snapshot():
        with db_session():
            return [
                [tuple(getattr(r, c.name) for c in model.__table__.columns)
                 for r in db.session.query(model).order_by(model.id)]
                for model in (DailyReport, DailyLineItem)]
    before = snapshot()
    w.tally()
    assert snapshot() == before


# ── the route ────────────────────────────────────────────────


def _url(y=2027, m=1):
    return f"/api/v2/monthly/{y}/{m}/tally"


def test_the_route_says_every_figure(client, test_store_id, monkeypatch):
    from api.Modules.Monthly.Services import tally as service
    from tests.Modules.Monthly.test_transactions_ledger import _admin
    monkeypatch.setattr(service, "FIRST_MONTH", (Y, M))
    w = World(test_store_id)
    txn = w.row(date(2026, 11, 12), -40_000, desc="WITHDRAWAL")
    w.row(date(2026, 11, 13), -500, "bank_charge_230")
    w.close(END, w.cash)
    w.balance(END, w.bank)
    monkeypatch.setattr("api.Modules.Monthly.Controllers.store_local_today", lambda *_: TODAY)
    r = client.get(_url(Y, M), headers=_admin(client, test_store_id))
    assert r.status_code == 200, r.get_json()
    b = r.get_json()
    assert (b["started"], b["final"], b["as_of"], b["tallies"]) == (True, True, "2026-11-30", False)
    # Only the places with money in them.
    assert b["places"] == [{"key": "cash", "opening": 5000.0, "closing": 5000.0},
                           {"key": "bank", "opening": 20000.0, "closing": 19595.0}]
    assert (b["opening"], b["closing"], b["net_profit"], b["gap"]) == (25000.0, 24595.0, -5.0, -400.0)
    assert b["reasons"] == [{"key": "needs_answer", "amount": -400.0, "day": "2026-11-12",
                             "text": "WITHDRAWAL", "transaction_id": txn}]
    assert (b["unexplained"], b["unknown"], b["slow"]) == (0.0, [], [])


def test_months_before_the_first_tally_have_none(client, test_store_id):
    from tests.Modules.Monthly.test_transactions_ledger import _admin
    b = client.get(_url(2026, 12), headers=_admin(client, test_store_id)).get_json()
    assert (b["started"], b["tallies"], b["places"]) == (False, None, [])


@pytest.mark.parametrize("pl,bank,status", [
    (True, True, 200), (True, False, 403), (False, True, 403),
])
def test_it_needs_the_pl_and_the_bank_rows(test_store_id, pl, bank, status):
    from tests.conftest import make_employee_client
    from tests.Modules.Monthly.test_transactions_ledger import _h
    c, jwt = make_employee_client(test_store_id, permissions={
        "monthly": {"read": pl}, "bank_sync": {"read": bank}})
    assert c.get(_url(), headers=_h(jwt)).status_code == status


def test_a_stranger_is_refused(client):
    assert client.get(_url()).status_code == 401

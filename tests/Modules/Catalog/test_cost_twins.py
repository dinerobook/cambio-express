"""What a carton and its single cost once they parted, moved or met again.

A store whose carton is taken off, linked to another item, deleted and put
back is held against its twin, where the very same invoices came at the
very same moments and nobody ever touched the link (``item_costs.py``). In
the first store a cost may be typed in the very save that links it or
corrects its number; in the twin it is typed on its own. Then the faults
readers found, one by one.

``VERIFY_SEEDS=0-300 pytest tests/Modules/Catalog/test_cost_twins.py``.
"""
from __future__ import annotations

import random
from datetime import timedelta

import pytest

from tests._app import db, db_session
from tests.Modules.Catalog.test_verify_random import (  # noqa: F401
    Shop, _bill, _by_day, _line, _made, _seeds, clock, shop,
)


def _delete(shop, bill):
    from api.Modules.Catalog.Services.invoices import delete_invoice
    delete_invoice(db.session, shop.sid, bill)
    db.session.commit()


def _pack(shop, one="1", ten="2"):
    single = _made(shop, one)
    return single, _made(shop, ten, pack_of_item_id=single.id, pack_units=10)


class Twins:
    """Two stores, one clock: what is done to both is done at one moment."""

    def __init__(self, seed, clock):
        self.dice, self.clock = random.Random(seed), clock
        self.shops = [Shop(2 * seed + 1, clock), Shop(2 * seed + 2, clock)]
        self.bills: dict[int, dict] = {}
        self.away, self.units = False, 10
        self.did: list[str] = []
        self.items = self.both(lambda s, _: (_made(s, "1"), None, _made(s, "3")))
        late = self.dice.random() < .5
        if late:
            self.new(9, [("one", 1, 200), ("other", 1, 300)])
        self.items = self.both(
            lambda s, i: (self.items[i][0], self.carton(i), self.items[i][2]))
        if not late:
            self.new(9, [("one", 1, 200), ("other", 1, 300)])

    def carton(self, i, cost=None):
        one = self.items[i][0]
        return _made(
            self.shops[i], "2", pack_of_item_id=one.id, pack_units=self.units,
            **({"cost": cost} if cost else {}),
        )

    def both(self, do):
        at, out, ends = self.clock.now, [], []
        for i, one in enumerate(self.shops):
            self.clock.now = at
            out.append(do(one, i))
            ends.append(self.clock.now)
        self.clock.now = max(ends)          # time goes back in neither
        return out

    def lines(self, i, spec):
        named = dict(zip(("one", "ten", "other"), self.items[i]))
        return [
            {**_line(named[n], cents / 100, quantity), "is_return": bool(back)}
            for n, quantity, cents, *back in spec
        ]

    @property
    def gone(self):
        """The first store's carton is deleted: goods of it that come now
        are a new item's, which the other store has no twin of."""
        return not self.items[0][1].is_active

    def spec(self):
        out = [
            (name, self.dice.randint(1, 9), self.dice.randint(50, 900) * size)
            for name, size in self.dice.choice([
                [("one", 1)], [("ten", 10)], *[[("one", 1), ("ten", 10)]] * 2,
            ][:1 if self.gone else None])
        ]
        name, quantity, cents = out[-1]
        odd = self.dice.random()
        if odd < .1:
            out[-1] = (name, quantity, 0)               # free
        elif odd < .2:
            out[-1] = (name, quantity, cents, "back")   # sent back
        return out

    def new(self, back, spec, verify=True):
        def do(shop, i):
            shop.number += 1
            from api.Modules.Catalog.Services.invoices import create_invoice
            saved = create_invoice(db.session, shop.sid, {
                "vendor_id": shop.vendor, "invoice_number": str(shop.number),
                "invoice_date": self.clock.today - timedelta(days=back),
                "verify": verify, "lines": self.lines(i, spec),
            }, created_by=None)
            db.session.commit()
            return int(saved.invoice.id)
        self.did.append(f"invoice {len(self.bills)}, {back} days back: {spec} {verify}")
        self.bills[len(self.did)] = {
            "ids": self.both(do), "ok": verify, "spec": spec}

    def change(self, key, **fields):
        spec = fields.pop("spec", None)
        self.both(lambda shop, i: shop.change(self.bills[key]["ids"][i], **fields, **(
            {"lines": self.lines(i, spec)} if spec else {})))
        if spec:
            self.bills[key]["spec"] = spec
        self.did.append(f"{key} changed: {spec} {fields}")

    def step(self):
        dice = self.dice
        what = dice.choice(
            ["new"] * 5 + ["lines"] * 4 + ["link"] * 4 + ["day"] * 3
            + ["undo", "verify", "verify", "delete", "date", "typed", "typed",
               "units"])
        key = dice.choice(sorted(self.bills)[1:] or [None])
        if what == "new":
            self.new(dice.randint(0, 6), self.spec(), dice.random() < .75)
        elif what == "day":
            self.clock.now += timedelta(days=dice.randint(1, 2))
            self.did.append(f"it is {self.clock.today}")
        elif what == "link":
            self.link()
        elif what == "typed" and not self.away:
            which = dice.choice([0, 0, 1])
            cost = dice.randint(1, 9) * (10 if which else 1)
            self.both(lambda s, i: s.update(self.items[i][which], cost=cost))
            self.did.append(f"the {'carton' if which else 'single'} costs {cost}")
        elif what == "units" and not self.away:
            self.units = units = dice.choice([6, 10, 12])
            typed = self.typed(.4)

            def hold(shop, i):
                ten = self.items[i][1]
                if i and typed:
                    shop.update(ten, pack_units=units)
                    shop.update(ten, cost=typed)
                else:
                    shop.update(ten, pack_units=units, **({"cost": typed} if typed else {}))

            self.both(hold)
            self.did.append(f"the carton holds {units}, typed {typed}")
        elif key is None:
            return
        elif what == "lines":
            ok = dice.random() < .8
            self.change(key, spec=self.spec(), verify=ok or None)
            self.bills[key]["ok"] = ok
        elif what == "undo" and self.bills[key]["ok"]:
            self.change(key, verify=False)
            self.bills[key]["ok"] = False
        elif what == "verify" and not self.bills[key]["ok"] and not (
            self.gone and any(line[0] == "ten" for line in self.bills[key]["spec"])
        ):
            self.change(key, verify=True)
            self.bills[key]["ok"] = True
        elif what == "delete":
            self.both(lambda s, i: _delete(s, self.bills[key]["ids"][i]))
            del self.bills[key]
            self.did.append(f"{key} deleted")
        elif what == "date":
            self.change(
                key, verify=self.bills[key]["ok"] or None,
                invoice_date=self.clock.today - timedelta(days=dice.randint(0, 6)))

    def typed(self, often):
        """A cost typed for the carton in the same save, or none: now and
        then the very one its singles make."""
        if self.dice.random() >= often:
            return None
        if self.dice.random() < .3:
            return int(self.items[0][0].cost_cents or 0) * self.units / 100
        return self.dice.randint(100, 9000) / 100

    def link(self):
        """In the first store only."""
        first, (one, ten, other) = self.shops[0], self.items[0]
        before = _by_day(first, one), _by_day(first, ten)
        way = self.dice.random()
        if self.away:
            was = self.units
            if not ten.is_active and self.dice.random() < .4:
                # Added again with another number in it: a correction.
                self.units = self.dice.choice([6, 10, 12])
            typed = self.typed(.4)

            def back(shop, i):
                if i:
                    if self.units != was:
                        shop.update(self.items[1][1], pack_units=self.units)
                    if typed:
                        shop.update(self.items[1][1], cost=typed)
                elif not ten.is_active:
                    assert self.carton(0, typed).id == ten.id
                else:
                    first.update(ten, pack_of_item_id=one.id, pack_units=self.units,
                                 **({"cost": typed} if typed else {}))

            self.both(back)
            self.did.append(f"put back with {self.units}, typed {typed}")
        elif way < .2:
            from api.Modules.Catalog.Services.items import delete_item
            delete_item(db.session, first.sid, int(ten.id))
            db.session.commit()
            self.did.append("carton deleted")
            assert _by_day(first, one) == before[0], "carton deleted"
        elif way < .6:
            first.update(ten, pack_of_item_id=None)
            self.did.append("taken off")
            assert (_by_day(first, one), _by_day(first, ten)) == before, "taken off"
        else:
            first.update(ten, pack_of_item_id=other.id, pack_units=5)
            self.did.append("moved")
            assert _by_day(first, one) == before[0], "moved"
        self.away = not self.away

    def check(self):
        for shop, items in zip(self.shops, self.items):
            for item in items:
                today = _by_day(shop, item)[-1] or 0
                assert today == int(item.cost_cents or 0), (item.name, "today")
        if not self.away:
            one, two = ([
                (_by_day(shop, item), int(item.cost_cents or 0)) for item in items[:2]
            ] for shop, items in zip(self.shops, self.items))
            assert one == two, "it was away, and that shows"


@pytest.mark.parametrize("seed", _seeds())
def test_a_carton_that_was_away_leaves_no_trace(seed, clock):
    with db_session():
        twins = Twins(seed, clock)
        for _ in range(20):
            try:
                twins.step()
                twins.check()
            except AssertionError as fault:
                raise AssertionError(f"store {seed}, after {twins.did}: {fault}") from fault


# ── What readers found ─────────────────────────────────────


def test_only_the_lines_that_said_a_kept_cost_take_it_back(shop):
    """Two brands on one paper, both cartons taken off, one corrected."""
    one, ten = _pack(shop)
    red, crate = _pack(shop, "3", "4")
    rest = [_line(red, 8.0, 10), _line(crate, 60.0, 5)]
    bill = _bill(shop, 4, one, 700.0, _line(ten, 70.0, 5), *rest)
    before = _by_day(shop, red), _by_day(shop, crate)
    shop.update(ten, pack_of_item_id=None)
    shop.update(crate, pack_of_item_id=None)
    saved = shop.change(
        bill, lines=[_line(one, 7.0, 10), _line(ten, 70.0, 5), *rest], verify=True)
    assert (one.cost_cents, ten.cost_cents) == (700, 7000)
    assert (_by_day(shop, red), _by_day(shop, crate)) == before
    if saved is not None:
        assert set(saved.cost_changed) == {int(one.id), int(ten.id)}


@pytest.mark.parametrize("then", ["corrected", "undone"])
def test_a_carton_that_moved_on_takes_its_wrong_line_with_it(shop, then):
    """The carton's line was ten times too much, and it holds another
    item now. The first single goes by its own line again."""
    one, ten = _pack(shop)
    other = _made(shop, "3")
    bill = _bill(shop, 4, one, 7.0, _line(ten, 700.0))
    assert one.cost_cents == 6427
    shop.update(ten, pack_of_item_id=other.id)
    assert (one.cost_cents, other.cost_cents) == (6427, 7000)
    if then == "corrected":
        shop.change(bill, lines=[_line(one, 7.0), _line(ten, 70.0)], verify=True)
        assert _by_day(shop, one)[-5:] == [700] * 5
        assert (ten.cost_cents, other.cost_cents) == (7000, 700)
    else:
        shop.change(bill, verify=False)
        assert not any(int(item.cost_cents or 0) for item in (one, ten, other))


def test_a_carton_keeps_its_past_with_a_single_that_has_none(shop):
    one, ten = _pack(shop)
    other = _made(shop, "3")
    _bill(shop, 5, one, 4.5)
    before = _by_day(shop, ten)
    shop.update(ten, pack_of_item_id=other.id)
    assert _by_day(shop, ten) == before
    shop.clock.now += timedelta(days=2)
    _bill(shop, 0, other, 6.0)
    assert _by_day(shop, ten) == [*before[2:], 4500, 6000]


@pytest.mark.parametrize("ago", [8, 5])
def test_a_kept_cost_goes_on_after_its_invoice_is_deleted(shop, ago):
    """An old invoice of the single verified after it takes over from
    neither: it was older then and is now, be it by an hour."""
    one, ten = _pack(shop)
    old = _bill(shop, ago, one, 1.0, verify=False)
    new = _bill(shop, 5, ten, 20.0)
    shop.change(old, verify=True)
    shop.clock.now += timedelta(days=3)
    shop.update(ten, pack_of_item_id=None)
    _delete(shop, new)
    before = _by_day(shop, one)
    assert before[-2:] == [200, 200]
    _bill(shop, 0, one, 3.0)
    assert _by_day(shop, one) == [*before[:-1], 300]


@pytest.mark.parametrize("then", ["taken off", "on another single"])
def test_a_carton_bought_before_it_was_linked_and_then_its_paper_corrected(shop, then):
    """Bought at 20.00, linked the day after, away again the day after
    that; the paper said 30.00. It is 30.00 on the day it was linked too,
    not only on those before and after."""
    one, ten, other = (_made(shop, code) for code in "123")
    bill = _bill(shop, 3, ten, 20.0)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    assert (one.cost_cents, ten.cost_cents) == (200, 2000)
    shop.clock.now += timedelta(days=1)
    # Typed after that paper: it wins over what the carton brings.
    shop.update(other, cost=4)
    shop.update(ten, pack_of_item_id=None if then == "taken off" else other.id)
    today = 2000 if then == "taken off" else 4000
    assert (_by_day(shop, ten)[-6:], ten.cost_cents) == ([2000] * 5 + [today], today)
    shop.change(bill, lines=[_line(ten, 30.0)], verify=True)
    today = 3000 if then == "taken off" else 4000
    assert (_by_day(shop, ten)[-6:], ten.cost_cents) == ([3000] * 5 + [today], today)
    # The single is on no paper: nothing else says what it cost.
    assert one.cost_cents == 200


@pytest.mark.parametrize("ago", [5, 0])
def test_an_older_paper_of_the_same_day_verified_after_they_parted(shop, ago):
    """Two of one day, the first one typed is the older one."""
    one, ten = _pack(shop)
    old = _bill(shop, ago, one, 1.0, verify=False)
    _bill(shop, ago, ten, 20.0)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, pack_of_item_id=None)
    before = _by_day(shop, one)
    shop.clock.now += timedelta(days=1)
    shop.change(old, verify=True)
    assert (one.cost_cents, _by_day(shop, one)[:-1]) == (200, before[1:])


def test_the_cost_box_of_a_carton_emptied(shop):
    """What was typed on it goes, on its single and the other carton
    too; what the invoice says stands again, from today on."""
    one, ten = _pack(shop)
    more = _made(shop, "3", pack_of_item_id=one.id, pack_units=20)
    _bill(shop, 3, one, 2.0)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, cost=30)
    assert [i.cost_cents for i in (one, ten, more)] == [300, 3000, 6000]
    shop.clock.now += timedelta(days=1)
    shop.update(ten, cost=0)
    assert [i.cost_cents for i in (one, ten, more)] == [200, 2000, 4000]
    assert [_by_day(shop, i)[-3:] for i in (one, ten, more)] == [
        [200, 300, 200], [2000, 3000, 2000], [4000, 6000, 4000]]
    _bill(shop, 9, one, 5.0)        # of long ago: worked out once more
    assert [_by_day(shop, i)[-3:] for i in (one, ten, more)] == [
        [200, 300, 200], [2000, 3000, 2000], [4000, 6000, 4000]]


@pytest.mark.parametrize("ago, costs", [(8, 200), (2, 100)])
@pytest.mark.parametrize("again", [False, True])
def test_a_cost_taken_away_then_parted_then_another_invoice(shop, ago, costs, again):
    """The cost box emptied, so the newest invoice's (2.00) counts. The
    carton is taken off (once more than once), then another invoice of
    the single is verified: an older one changes nothing, a newer one
    does."""
    one, ten = _pack(shop)
    late = _bill(shop, ago, one, 1.0, verify=False)
    _bill(shop, 5, ten, 20.0)
    shop.update(one, cost=9)
    shop.clock.now += timedelta(minutes=5)
    shop.update(one, cost=0)
    assert one.cost_cents == 200
    shop.update(ten, pack_of_item_id=None)
    if again:
        shop.update(ten, pack_of_item_id=one.id, pack_units=10)
        shop.update(ten, pack_of_item_id=None)
    before = _by_day(shop, one)
    shop.clock.now += timedelta(minutes=5)
    shop.change(late, verify=True)
    assert (one.cost_cents, _by_day(shop, one)[-1]) == (costs, costs)
    if ago == 8:
        assert _by_day(shop, one)[-5:] == before[-5:]
    shop.clock.now += timedelta(days=1)
    _bill(shop, 9, one, 5.0)        # of long ago: worked out once more
    assert (one.cost_cents, _by_day(shop, one)[-1]) == (costs, costs)


@pytest.mark.parametrize("back", ["undone", "deleted"])
def test_a_cost_taken_away_then_parted_then_its_own_paper_taken_back(shop, back):
    """The paper with both on it (1.93 each) goes. The box was emptied, so
    the older one of the single (1.00) says what it costs: not nothing."""
    one, ten = _pack(shop)
    _bill(shop, 8, one, 1.0)
    both = _bill(shop, 5, one, 1.2, _line(ten, 20.0))
    assert one.cost_cents == 193            # 21.20 for 11
    shop.update(one, cost=9)
    shop.clock.now += timedelta(minutes=5)
    shop.update(one, cost=0)
    shop.update(ten, pack_of_item_id=None)
    assert one.cost_cents == 193
    shop.clock.now += timedelta(minutes=5)
    if back == "undone":
        shop.change(both, verify=False)
    else:
        _delete(shop, both)
    assert (one.cost_cents, _by_day(shop, one)[-1]) == (100, 100)


def test_a_kept_cost_that_goes_holds_up_no_older_paper(shop):
    """The box was emptied on Monday. A paper of the carton, verified on
    Tuesday, said 2.00 for Monday too, and that was kept when they parted.
    It is of Tuesday and the single is on it: Monday costs what the older
    paper says."""
    one, ten = _pack(shop)
    old = _bill(shop, 8, one, 1.0, verify=False)
    bill = _bill(shop, 5, ten, 20.0, verify=False)
    shop.update(one, cost=9)
    shop.clock.now += timedelta(minutes=5)
    shop.update(one, cost=0)
    shop.clock.now += timedelta(days=1)
    shop.change(bill, verify=True)
    shop.update(ten, pack_of_item_id=None)
    shop.change(old, verify=True)
    assert _by_day(shop, one)[-2:] == [200, 200]
    shop.change(bill, verify=True, invoice_date=shop.clock.today,
                lines=[_line(ten, 20.0), _line(one, 3.0)])
    assert _by_day(shop, one)[-3:] == [100, 100, 300]


def test_what_a_carton_kept_elsewhere_holds_up_no_invoice_of_its_single(shop):
    from api.Modules.Catalog.Services.items import delete_item
    one, ten = _pack(shop)
    other = _made(shop, "3")
    late = _bill(shop, 8, other, 1.5, verify=False)
    _bill(shop, 5, one, 2.0)
    delete_item(db.session, shop.sid, int(ten.id))
    db.session.commit()
    shop.clock.now += timedelta(days=1)
    ten = _made(shop, "2", pack_of_item_id=other.id, pack_units=10, cost=30)
    assert (ten.cost_cents, other.cost_cents) == (3000, 300)
    shop.clock.now += timedelta(days=1)
    shop.change(late, verify=True)
    assert (ten.cost_cents, other.cost_cents) == (1500, 150)


@pytest.mark.parametrize("how", ["its own cost", "moved"])
@pytest.mark.parametrize("then", ["corrected", "deleted", "to verify again"])
def test_a_linked_carton_follows_whatever_its_single_costs(shop, how, then):
    """From the day it is linked, though it had a cost of its own."""
    one = _made(shop, "1", cost=3)
    shop.clock.now += timedelta(days=1)
    bill = _bill(shop, 1, one, 4.0)
    if how == "moved":
        ten = _made(shop, "2", pack_of_item_id=_made(shop, "3", cost=2).id, pack_units=10)
    else:
        ten = _made(shop, "2", cost=15)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    assert (one.cost_cents, ten.cost_cents) == (400, 4000)
    if then == "corrected":
        shop.change(bill, lines=[_line(one, 5.0)], verify=True)
        want = 500
    else:
        # Back to what was typed on it.
        if then == "deleted":
            _delete(shop, bill)
        else:
            shop.change(bill, lines=[_line(one, 6.0)])
        want = 300
    assert (one.cost_cents, ten.cost_cents) == (want, want * 10)
    if then == "to verify again":
        shop.change(bill, verify=True)
        assert (one.cost_cents, ten.cost_cents) == (600, 6000)
    # Taken off again, it costs what it did.
    before = _by_day(shop, one), _by_day(shop, ten)
    shop.update(ten, pack_of_item_id=None)
    assert (_by_day(shop, one), _by_day(shop, ten)) == before


def test_a_carton_put_back_before_its_invoice_is_verified(shop):
    one, ten = _pack(shop)
    bill = _bill(shop, 4, ten, 200.0)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, pack_of_item_id=None)
    shop.change(bill, lines=[_line(ten, 20.0)])
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    shop.change(bill, verify=True)
    assert _by_day(shop, one)[-5:] == [200] * 5
    assert _by_day(shop, ten)[-5:] == [2000] * 5


@pytest.mark.parametrize("parted", [False, True])
def test_of_two_invoices_of_one_date_the_newer_one_wins(shop, parted):
    """Also where the older one is verified after they parted."""
    one, ten = _pack(shop)
    old = _bill(shop, 3, one, 1.0, verify=False)
    _bill(shop, 3, ten, 20.0)
    if parted:
        shop.update(ten, pack_of_item_id=None)
    shop.change(old, verify=True)
    assert _by_day(shop, one)[-4:] == [200] * 4
    assert _by_day(shop, ten)[-4:] == [2000] * 4


def test_a_carton_without_a_cost_yet_brings_none(shop):
    """Linked before either was ever bought: the first invoice says it
    for both, on whichever it is, and before it neither cost anything."""
    one, ten = _pack(shop)
    shop.clock.now += timedelta(days=1)
    _bill(shop, 0, ten, 20.0)
    assert _by_day(shop, one)[-2:] == [None, 200]
    assert _by_day(shop, ten)[-2:] == [None, 2000]


def test_a_carton_put_back_twice_follows_on_every_day_it_was_linked(shop):
    """An invoice corrected to an earlier date reaches the days of the
    first link too: the row of that link follows again, once it is back."""
    one, ten = _pack(shop)
    shop.update(one, cost=3)
    for link in (None, one.id, None):
        shop.clock.now += timedelta(days=1)
        shop.update(ten, pack_of_item_id=link, pack_units=10 if link else None)
    bill = _bill(shop, 0, one, 4.0)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    assert _by_day(shop, ten)[-4:] == [3000, 3000, 3000, 4000]
    shop.change(
        bill, verify=True, invoice_date=shop.clock.today - timedelta(days=2),
    )
    assert _by_day(shop, one)[-4:] == [300, 400, 400, 400]
    assert _by_day(shop, ten)[-4:] == [3000, 4000, 4000, 4000]


@pytest.mark.parametrize("then", ["corrected", "deleted", "to verify again"])
def test_a_new_carton_goes_by_its_single(shop, then):
    one = _made(shop, "1")
    bill = _bill(shop, 1, one, 3.0)
    shop.clock.now += timedelta(days=1)
    ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=10)
    assert ten.cost_cents == 3000
    assert _history(ten) == [(3000, "item")]
    shop.clock.now += timedelta(days=1)
    if then == "corrected":
        shop.change(bill, lines=[_line(one, 2.0)], verify=True)
        want = 200
    elif then == "deleted":
        _delete(shop, bill)
        want = 0
    else:
        shop.change(bill, lines=[_line(one, 2.5)])
        shop.change(bill, verify=True)
        want = 250
    assert (one.cost_cents, ten.cost_cents) == (want, want * 10)


def test_a_carton_added_again_follows_too(shop):
    one, ten = _pack(shop)
    shop.update(ten, cost=50)
    bill = _bill(shop, 0, one, 3.0)
    from api.Modules.Catalog.Services.items import delete_item
    delete_item(db.session, shop.sid, int(ten.id))
    db.session.commit()
    shop.clock.now += timedelta(days=1)
    again = _made(shop, "2", pack_of_item_id=one.id, pack_units=10)
    assert (again.id, again.cost_cents) == (ten.id, 3000)
    shop.change(bill, lines=[_line(one, 2.0)], verify=True)
    assert (one.cost_cents, again.cost_cents) == (200, 2000)


def test_a_cost_typed_on_a_carton_is_typed_on_its_single_too(shop):
    """Also where the single's cent does not change by it: an invoice
    verified before is not asked again by either."""
    one, ten = _pack(shop)
    bill = _bill(shop, 0, one, 3.0)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, cost=29.99)
    assert (one.cost_cents, ten.cost_cents) == (300, 2999)
    shop.change(bill, lines=[_line(one, 2.0)], verify=True)
    assert (one.cost_cents, ten.cost_cents) == (300, 2999)


def test_another_number_in_the_carton_moves_what_was_typed_on_its_single(shop):
    one, ten = _pack(shop)
    shop.update(one, cost=3)
    shop.clock.now += timedelta(days=2)
    shop.update(one, cost=4)
    shop.clock.now += timedelta(days=2)
    assert _by_day(shop, ten)[-5:] == [3000, 3000, 4000, 4000, 4000]
    shop.update(ten, pack_units=12)
    assert _by_day(shop, ten)[-5:] == [3600, 3600, 4800, 4800, 4800]
    assert one.cost_cents == 400


def test_another_number_in_the_carton_keeps_what_was_typed_on_it(shop):
    """36.00 for the carton stays 36.00: it holds 12, so one is 3.00, and
    was since it was typed."""
    one, ten = _pack(shop)
    shop.update(ten, cost=36)
    shop.clock.now += timedelta(days=2)
    assert (one.cost_cents, ten.cost_cents) == (360, 3600)
    shop.update(ten, pack_units=12, cost=36)
    assert (one.cost_cents, ten.cost_cents) == (300, 3600)
    assert _by_day(shop, one)[-3:] == [300] * 3
    assert _by_day(shop, ten)[-3:] == [3600] * 3


def test_a_file_that_gives_both_their_cost_is_right_on_both(shop):
    """Also where one of them had that cost already."""
    from api.Modules.Catalog.Services.modisoft_import import run_import
    from tests._xlsx import make_xlsx
    from tests.Modules.Catalog.test_universal_products import HEADER, _row
    one, ten = _pack(shop)
    bill = _bill(shop, 5, one, 2.0)
    shop.update(ten, cost=28)
    run_import(db.session, shop.sid, make_xlsx([HEADER, *(
        _row(code, code, units=1, case_cost=cost)
        for code, cost in (("1", 3.0), ("2", 28.0))
    )]), apply=True)
    db.session.commit()
    assert (one.cost_cents, ten.cost_cents) == (300, 2800)
    shop.change(bill, lines=[_line(one, 2.5)], verify=True)
    assert (one.cost_cents, ten.cost_cents) == (300, 2800)


def test_a_cost_typed_on_a_carton_keeps_its_cents(shop):
    """40.00 for 12 is 3.33 for one, and 12 of those are not 39.96."""
    one, twelve = _pack(shop)
    shop.update(twelve, pack_units=12)
    shop.update(twelve, cost=40)
    more = _made(shop, "3", pack_of_item_id=one.id, pack_units=24)
    assert [i.cost_cents for i in (one, twelve, more)] == [333, 4000, 8000]
    shop.update(twelve, pack_of_item_id=None)
    shop.update(twelve, pack_of_item_id=one.id, pack_units=12)
    assert [i.cost_cents for i in (one, twelve, more)] == [333, 4000, 8000]
    # What is typed on the single since is what counts.
    shop.update(one, cost=3)
    assert [i.cost_cents for i in (one, twelve, more)] == [300, 3600, 7200]


@pytest.mark.parametrize("line", ["free", "sent back"])
def test_a_line_that_says_no_cost_takes_none_away(shop, line):
    one, ten = _pack(shop)
    other = {
        **_line(one, 0.0 if line == "free" else 2.0, 5), "is_return": line != "free",
    }
    bill = _bill(shop, 2, ten, 150.0, other)
    was = one.cost_cents
    assert was
    shop.update(ten, pack_of_item_id=None)
    shop.change(bill, lines=[_line(ten, 160.0), other], verify=True)
    assert (one.cost_cents, ten.cost_cents) == (was, 16000)


def test_a_single_without_a_cost_leaves_its_carton_none(shop):
    """The cost box of the single emptied: not back to an older one."""
    one, ten = _pack(shop)
    shop.update(one, cost=3)
    shop.clock.now += timedelta(days=1)
    shop.update(one, cost=0)
    assert (one.cost_cents, ten.cost_cents) == (0, 0)


def _history(item):
    from api.Modules.Catalog.Services.prices import changes_query
    rows = changes_query(db.session, int(item.store_id), int(item.id))
    return [(row.cost_cents, row.source) for row in rows][::-1]


def _to_check(shop):
    from api.Modules.Catalog.Services.price_checks import costs_up
    return {str(row.item.pos_code) for row in costs_up(db.session, shop.sid)}


@pytest.mark.parametrize("since", [None, 3.8])
def test_a_cost_typed_on_a_new_carton_beats_an_older_invoice(shop, since):
    """The very save that makes it: 40.00 typed over the 36.00 filled in."""
    one = _made(shop, "1", price=5)
    shop.clock.now += timedelta(days=1)
    _bill(shop, 0, one, 3.6)
    shop.clock.now += timedelta(days=1)
    if since:
        shop.update(one, cost=since)
        shop.clock.now += timedelta(days=1)
    ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=10, cost=40)
    more = _made(shop, "3", pack_of_item_id=one.id, pack_units=20)
    assert [i.cost_cents for i in (one, ten, more)] == [400, 4000, 8000]
    assert _by_day(shop, one)[-2:] == [380 if since else 360, 400]
    assert _history(ten)[-1] == (4000, "item")
    assert _to_check(shop) == {"1"}          # 28.0 % was kept, now 20.0
    # As one linked first and typed after: whom it is bought from too.
    assert ten.vendor_id == more.vendor_id == one.vendor_id == shop.vendor


@pytest.mark.parametrize("of", ["its single", "a carton taken off since"])
def test_a_price_to_check_stays_when_another_invoice_is_saved(shop, of):
    """Its cost was the invoice's this morning and typed higher on the
    other carton at noon. The invoice still says what the price was
    decided at, so free goods that come after lunch decide nothing."""
    one = _made(shop, "1", price=9)
    if of == "its single":
        _bill(shop, 1, one, 3.6)
    else:
        old = _made(shop, "4", pack_of_item_id=one.id, pack_units=10)
        _bill(shop, 1, old, 36)
        shop.update(old, pack_of_item_id=None)
    ten = _made(shop, "2", price=60, pack_of_item_id=one.id, pack_units=10)
    more = _made(shop, "3", price=200, pack_of_item_id=one.id, pack_units=20)
    assert (ten.cost_cents, _to_check(shop)) == (3600, set())
    shop.update(more, cost=90)
    assert (ten.cost_cents, _to_check(shop)) == (4500, {"1", "2"})
    _bill(shop, 0, one, 0)
    assert (ten.cost_cents, _to_check(shop)) == (4500, {"1", "2"})


@pytest.mark.parametrize("beside", ["two free cans", "a can sent back"])
def test_a_carton_taken_off_moves_no_other_carton(shop, beside):
    """A 24-pack at 10.00 with cans beside it that cost nothing. The can
    costs 0.42, the 12-pack 12/24 of 10.00, or 12/26 with two cans free.
    That stays, not 12 x 0.42, also when the can comes free once more."""
    one = _made(shop, "1", price=2)
    case = _made(shop, "3", price=15, pack_of_item_id=one.id, pack_units=24)
    free = beside == "two free cans"
    can = _line(one, 0, 2) if free else {**_line(one, .42), "is_return": True}
    _bill(shop, 6, case, 10.0, can)
    shop.clock.now += timedelta(days=1)
    pack = _made(shop, "2", price=7, pack_of_item_id=one.id, pack_units=12)
    costs = 462 if free else 500            # 1000 x 12 / 26, or / 24
    assert pack.cost_cents == costs
    shop.clock.now += timedelta(days=2)
    shop.update(case, pack_of_item_id=None)
    before = _by_day(shop, pack)
    assert (before[-3:], pack.cost_cents) == ([costs] * 3, costs)
    shop.clock.now += timedelta(days=1)
    _bill(shop, 0, one, 0)
    assert (_by_day(shop, pack)[-4:], pack.cost_cents) == ([costs] * 4, costs)


def test_a_new_price_for_the_whole_group_is_decided_beside_the_new_cost(shop):
    """One save: a second carton in the group, its cost and price typed."""
    from api.Modules.Catalog.Models import PriceGroup
    group = PriceGroup(store_id=shop.sid, name="Cartons")
    db.session.add(group)
    db.session.commit()
    one = _made(shop, "1", price=9, cost=3.6)
    in_group = {"pack_of_item_id": one.id, "pack_units": 10, "price_group_id": group.id}
    ten = _made(shop, "2", price=60, **in_group)
    more = _made(shop, "3", price=65, cost=45, price_whole_group=True, **in_group)
    assert [(i.price_cents, i.cost_cents, i.price_cost_cents) for i in (ten, more)] == [
        (6500, 4500, 4500), (6500, 4500, 4500)]
    assert _to_check(shop) == {"1"}


def test_a_second_carton_typed_is_the_first_ones_cost_too(shop):
    one, ten = _pack(shop)
    _bill(shop, 1, ten, 36.0)
    more = _made(shop, "3", price=100, pack_of_item_id=one.id, pack_units=20, cost=70)
    assert [i.cost_cents for i in (one, ten, more)] == [350, 3500, 7000]
    assert "3" not in _to_check(shop)


@pytest.mark.parametrize("how", ["linked", "moved", "picked again"])
def test_an_item_that_was_there_goes_by_its_single(shop, how):
    one = _made(shop, "1")
    if how == "linked":
        ten = _made(shop, "2")
    elif how == "moved":
        other = _made(shop, "3", cost=2)
        ten = _made(shop, "2", pack_of_item_id=other.id, pack_units=10)
    else:
        ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=6)
    bill = _bill(shop, 1, one, 36.0)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    assert (one.cost_cents, ten.cost_cents) == (3600, 36000)
    shop.clock.now += timedelta(days=1)
    # One was ten times too much; what the carton held never was typed.
    shop.change(bill, lines=[_line(one, 3.6)], verify=True)
    assert _by_day(shop, one)[-4:] == [360] * 4
    assert _by_day(shop, ten)[-2:] == [3600] * 2
    _delete(shop, bill)
    assert (one.cost_cents, ten.cost_cents) == (0, 0)


def test_what_a_carton_follows_changes_nothing_anybody_typed(shop):
    one = _made(shop, "1", cost=3.6)
    ten = _made(shop, "2")
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    shop.clock.now += timedelta(days=2)
    shop.update(ten, pack_units=12)
    assert _by_day(shop, one)[-3:] == [360] * 3
    assert _by_day(shop, ten)[-3:] == [4320] * 3
    # The cents of another carton: 40.00 for 12, though 24 singles at
    # 3.33 are 79.92.
    shop.update(ten, cost=40)
    more = _made(shop, "3")
    shop.update(more, pack_of_item_id=one.id, pack_units=24)
    assert [i.cost_cents for i in (one, ten, more)] == [333, 4000, 8000]


@pytest.mark.parametrize("road", ["corrected", "deleted and added again"])
def test_both_roads_to_another_number_in_the_carton_are_one(shop, road):
    """36.00 typed for 10, and it holds 12. Nobody touches its past."""
    from api.Modules.Catalog.Services.items import delete_item
    one = _made(shop, "1", price=5)
    ten = _made(shop, "2", price=60, pack_of_item_id=one.id, pack_units=10, cost=36)
    shop.clock.now += timedelta(days=2)
    if road == "corrected":
        shop.update(ten, pack_units=12)
    else:
        delete_item(db.session, shop.sid, int(ten.id))
        db.session.commit()
        shop.clock.now += timedelta(days=1)
        ten = _made(shop, "2", price=60, pack_of_item_id=one.id, pack_units=12)
    assert _by_day(shop, one)[-3:] == [300] * 3
    assert _by_day(shop, ten)[-3:] == [3600] * 3
    assert _history(one)[-1] == (300, "item")
    # And once more: it is still the 36.00 that was typed.
    shop.update(ten, pack_units=9)
    assert (one.cost_cents, ten.cost_cents) == (400, 3600)
    shop.update(ten, pack_units=12)
    # The price was decided beside 3.00, so 3.60 is worth a look.
    assert _to_check(shop) == set()
    _bill(shop, 0, one, 3.6)
    assert "1" in _to_check(shop)


def _count(shop, item, quantity):
    from api.Modules.Catalog.Services.stock import count_item
    count_item(db.session, item, quantity, by_name="Sara")
    db.session.commit()


def _left(shop, item):
    return shop.seen()[int(item.id)]["on hand"]


@pytest.mark.parametrize("road", ["corrected", "deleted and added again"])
@pytest.mark.parametrize("cost", [None, 36, 40])
def test_both_roads_are_one_for_stock_and_prices_too(shop, road, cost):
    """Five cartons of ten came, and they were twelve."""
    from api.Modules.Catalog.Services.items import delete_item
    one, ten = _made(shop, "1", price=5), None
    ten = _made(shop, "2", price=48, pack_of_item_id=one.id, pack_units=10)
    _count(shop, one, 0)
    shop.clock.now += timedelta(days=1)
    _bill(shop, 0, ten, 36.0, _line(ten, 36.0, 4))
    assert (one.cost_cents, _left(shop, one)) == (360, 50)
    shop.clock.now += timedelta(days=1)
    typed = {"cost": cost} if cost else {}
    if road == "corrected":
        # The very cost it then has is nothing new.
        shop.update(ten, pack_units=12, **typed)
    else:
        delete_item(db.session, shop.sid, int(ten.id))
        db.session.commit()
        assert _left(shop, one) == 50
        ten = _made(shop, "2", price=48, pack_of_item_id=one.id, pack_units=12, **typed)
    assert _left(shop, one) == 60
    want = 333 if cost == 40 else 300
    assert (one.cost_cents, ten.cost_cents) == (want, (cost or 36) * 100)
    assert (one.price_cost_cents, ten.price_cost_cents) == (300, (cost or 36) * 100)
    shop.clock.now += timedelta(days=1)
    _bill(shop, 0, ten, 42.0)
    assert "2" in _to_check(shop)


@pytest.mark.parametrize("cost, single", [(43.2, 360), (36, 300), (43.21, 360)])
def test_a_cost_typed_with_the_right_number_counts(shop, cost, single):
    """36.00 for ten, and the page says 12 now, beside a cost somebody
    worked out in his head: 12 x 3.60. Before today it was 36.00."""
    one = _made(shop, "1")
    ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=10, cost=36)
    shop.clock.now += timedelta(days=2)
    shop.update(ten, pack_units=12, cost=cost)
    assert _by_day(shop, one)[-3:] == [300, 300, single]
    assert _by_day(shop, ten)[-3:] == [3600, 3600, round(cost * 100)]


def test_the_cost_it_had_typed_beside_another_number_counts(shop):
    """Its single was bought at 3.60. 36.00 is for twelve, somebody says."""
    one, ten = _pack(shop)
    _bill(shop, 1, one, 3.6)
    shop.update(ten, pack_units=12, cost=36)
    assert (one.cost_cents, ten.cost_cents) == (300, 3600)


def test_a_cost_typed_twice_in_a_day_decides_no_price_anew(shop):
    """The carton's price was decided beside 10.00 that morning. Its row
    of that day follows the single's new cost, and that is all."""
    from api.Modules.Catalog.Services.item_costs import settle_costs
    one, ten = _made(shop, "1", cost=1), _made(shop, "2", price=3, cost=1.5)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    shop.update(one, cost=0.88)
    assert (ten.cost_cents, ten.price_cost_cents) == (880, 1000)
    settle_costs(db.session, shop.sid, {int(one.id)})
    assert (ten.cost_cents, ten.price_cost_cents) == (880, 1000)


def test_a_deleted_carton_loses_no_day_when_an_invoice_is_dated_anew(shop):
    """90.00 typed on it that day, and an invoice verified after says
    another cost, until it is to verify again."""
    from api.Modules.Catalog.Services.items import delete_item
    one, ten = _pack(shop)
    shop.update(ten, cost=90)
    bill = _bill(shop, 3, one, 8.0)
    delete_item(db.session, shop.sid, int(ten.id))
    db.session.commit()
    shop.change(
        bill, verify=True, invoice_date=shop.clock.today - timedelta(days=5),
    )
    shop.clock.now += timedelta(days=1)
    ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=10)
    shop.change(bill, verify=False)
    assert _by_day(shop, one)[-2:] == [900, 900]
    assert _by_day(shop, ten)[-2:] == [9000, 9000]


def test_the_link_turned_round_leaves_the_past_alone(shop):
    """The carton was the single all along: 36.00 was typed for ten."""
    one = _made(shop, "1")
    ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=10, cost=36)
    shop.clock.now += timedelta(days=2)
    shop.update(ten, pack_of_item_id=None)
    before = _by_day(shop, one), _by_day(shop, ten)
    shop.update(one, pack_of_item_id=ten.id, pack_units=10)
    assert _by_day(shop, one)[:-1] == before[0][:-1]
    assert _by_day(shop, ten) == before[1]
    assert one.cost_cents == 36000

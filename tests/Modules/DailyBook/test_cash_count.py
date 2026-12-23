"""A day nobody counted is neither a loss nor a gain (owner,
2026-12-22). `Services/cash_count.py`, INVARIANTS "A day nobody
counted". Figures are made up."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

import pytest

from api.Modules.DailyBook.Models import DailyReport
from api.Modules.DailyBook.Services.cash_count import settle

D = date(2026, 3, 2)


def _days(*specs):
    """Days in a row; each opens with what the last kept one left."""
    out, opening = [], None
    for n, spec in enumerate(specs):
        spec = dict(spec)
        locked = spec.pop("locked", False)
        pinned = spec.pop("pinned", None)
        r = DailyReport(store_id=1, report_date=D + timedelta(days=n), **spec)
        if "forward_balance" not in spec and opening is not None:
            r.forward_balance_cents = opening
        if pinned is not None:
            r.forward_balance_cents = r.forward_balance_override_cents = pinned * 100
        r.locked_at = datetime(2026, 3, 30) if locked else None
        r.over_short_cents = r.computed_over_short_cents
        if r.safe_balance_cents or r.outside_cash_drops_cents or r.cash_deposit_cents:
            opening = (r.safe_balance_cents or 0) + (r.outside_cash_drops_cents or 0)
        out.append(r)
    return out


def _read(*specs):
    s = settle(_days(*specs))
    n = lambda d: (d - D).days                                    # noqa: E731
    return (
        {n(d): c / 100 for d, c in s.figures.items()},
        [n(d) for d in s.uncounted],
        {n(d): [n(w) for w in ws] for d, ws in s.together.items()},
    )


OPEN = {"forward_balance": 1000.0, "safe_balance": 1000.0}


def test_every_day_counted_is_each_days_own_figure():
    assert _read(
        OPEN, {"taxable_sales": 200.0, "safe_balance": 1195.0},
        {"taxable_sales": 100.0, "safe_balance": 1298.0},
    ) == ({0: 0.0, 1: -5.0, 2: 3.0}, [], {})


def test_the_day_still_open_is_not_a_loss():
    figures, uncounted, _ = _read(OPEN, {"taxable_sales": 500.0})
    assert (figures, uncounted) == ({0: 0.0}, [1])


def test_a_drop_during_the_day_is_not_the_count():
    figures, uncounted, _ = _read(
        OPEN, {"taxable_sales": 500.0, "outside_cash_drops": 200.0},
    )
    assert (figures, uncounted) == ({0: 0.0}, [1])


def test_a_forgotten_count_is_read_with_the_next_one():
    """500 came in on the forgotten day and lies in the next count:
    alone, the next day would be 500 over."""
    figures, uncounted, together = _read(
        OPEN, {"taxable_sales": 500.0},
        {"taxable_sales": 300.0, "safe_balance": 1798.0},
    )
    assert figures == {0: 0.0, 2: -2.0}
    assert uncounted == [1]
    assert together == {2: [1]}


def test_a_day_with_only_a_bank_withdrawal_on_it_is_left_out():
    """Nobody wrote what the cash was used for, and the next count
    balances without it."""
    figures, uncounted, together = _read(
        OPEN, {"from_bank": 60_000.0}, {"from_bank": 40_000.0},
        {"taxable_sales": 300.0, "safe_balance": 1303.0},
    )
    assert figures == {0: 0.0, 3: 3.0}
    assert uncounted == [1, 2]
    assert together == {}


def test_a_drop_and_a_forgotten_safe_join_the_next_count():
    """The next day opened with the 200 dropped alone, so it is 1,300
    over and the forgotten day 1,300 short: one real figure, -4."""
    figures, uncounted, together = _read(
        OPEN, {"taxable_sales": 500.0, "outside_cash_drops": 200.0},
        {"taxable_sales": 100.0, "safe_balance": 1596.0},
    )
    assert figures == {0: 0.0, 2: -4.0}
    assert (uncounted, together) == ([1], {2: [1]})


def test_missing_cash_that_never_turns_up_is_a_loss_when_it_is_found():
    """On the day of the count, never on the day already past."""
    figures, uncounted, together = _read(
        OPEN, {"taxable_sales": 500.0, "outside_cash_drops": 200.0},
        {"taxable_sales": 100.0, "safe_balance": 300.0},
    )
    assert figures == {0: 0.0, 2: -1300.0}
    assert (uncounted, together) == ([1], {2: [1]})


@pytest.mark.parametrize("days, last", [
    # A forgotten day of sales, then a count that is really short.
    ([{"taxable_sales": 500.0}, {"taxable_sales": 300.0, "safe_balance": 1500.0}], -300.0),
    ([{"taxable_sales": 500.0}, {"taxable_sales": 300.0, "safe_balance": 1300.0}], -500.0),
    ([{"taxable_sales": 60.0}, {"taxable_sales": 500.0, "safe_balance": 1510.0}], -50.0),
    # The next opening cash typed by hand is believed.
    ([{"taxable_sales": 500.0},
      {"forward_balance": 1200.0, "taxable_sales": 300.0, "safe_balance": 1500.0}], 0.0),
    # The drawer really was empty after paying checks.
    ([{"from_bank": 9000.0, "checks_deposit": 10_000.0},
      {"from_bank": 5000.0, "taxable_sales": 100.0, "safe_balance": 5100.0}], 0.0),
    ([{"from_bank": 60_000.0, "checks_deposit": 60_500.0},
      {"taxable_sales": 300.0, "safe_balance": 800.0}], 0.0),
    # A withdrawal nobody explained beside a normal forgotten day.
    ([{"from_bank": 9000.0}, {"taxable_sales": 500.0},
      {"taxable_sales": 100.0, "safe_balance": 1600.0}], 0.0),
    # Locked after a small drop, the safe forgotten.
    ([{"taxable_sales": 500.0, "outside_cash_drops": 100.0, "locked": True},
      {"taxable_sales": 100.0, "safe_balance": 1600.0}], 0.0),
])
def test_the_count_finds_what_is_really_missing(days, last):
    figures, _, _ = _read(OPEN, *days)
    assert {n: c for n, c in figures.items() if c} == ({len(days): last} if last else {})


def test_a_day_with_only_money_going_out_is_no_gain():
    figures, uncounted, _ = _read({"cash_purchases": 400.0}, {"cash_purchases": 100.0})
    assert (figures, uncounted) == ({}, [0, 1])


def test_a_stores_very_first_count_has_nothing_to_measure_against():
    """Weeks of sales, nobody ever counted or said what was in the
    drawer: the first count is no loss of all those sales."""
    weeks = [{"taxable_sales": 800.0}] * 20
    count = {"taxable_sales": 200.0, "safe_balance": 1195.0}
    figures, _, together = _read(*weeks, count, {"taxable_sales": 100.0, "safe_balance": 1290.0})
    assert (figures, together) == ({20: 0.0, 21: -5.0}, {})
    # The opening cash typed for that day is something to go by.
    figures, _, _ = _read(*weeks, {**count, "pinned": 1000})
    assert figures == {20: -5.0}


@pytest.mark.parametrize("day", [
    {"taxable_sales": 20_000.0, "cash_deposit": 20_000.0},
    {"taxable_sales": 20_000.0, "cash_deposit": 20_000.0, "locked": True},
    {"taxable_sales": 500.0, "cash_deposit": 800.0, "locked": True},
])
def test_the_drawers_own_cash_left_out_beside_a_big_deposit(day):
    left = 1000.0 + day["taxable_sales"] - day["cash_deposit"]
    figures, uncounted, _ = _read(
        OPEN, day, {"taxable_sales": 100.0, "safe_balance": left + 100.0})
    assert (figures, uncounted) == ({0: 0.0, 2: 0.0}, [1])


def test_a_deposit_every_second_day_counts_both_days():
    figures, _, _ = _read({"taxable_sales": 500.0, "cash_deposit": 500.0},
                          *([{"taxable_sales": 500.0},
                             {"taxable_sales": 500.0, "cash_deposit": 950.0}] * 3))
    assert figures == {0: 0.0, 2: -50.0, 4: -50.0, 6: -50.0}


@pytest.mark.parametrize("days", [
    [OPEN, *([{"from_bank": 3000.0}] * 40), {"taxable_sales": 200.0, "safe_balance": 5200.0}],
    [OPEN, *([{"from_bank": 3000.0}] * 10), {"taxable_sales": 200.0, "safe_balance": 5200.0}],
    [{"from_bank": 3000.0}, {"taxable_sales": 200.0, "safe_balance": 5200.0}],
    [OPEN, {"taxable_sales": 500.0}, *([{"from_bank": 3000.0}] * 33),
     {"taxable_sales": 100.0, "safe_balance": 1600.0}],
])
def test_bank_only_days_never_make_up_a_gain(days):
    figures, _, together = _read(*days)
    assert figures[len(days) - 1] == 0.0
    assert not [w for w in together.get(len(days) - 1, []) if "from_bank" in days[w]]


@pytest.mark.parametrize("before, count, real", [
    # A closed day, saved empty: no guess about it, the short is real.
    ([{"locked": True}], {"taxable_sales": 500.0, "safe_balance": 1300.0}, -200.0),
    ([{}], {"taxable_sales": 500.0, "safe_balance": 100.0}, -1400.0),
    ([{}], {"taxable_sales": 500.0, "safe_balance": 1700.0}, 200.0),
    ([{"taxable_sales": 400.0}, {}], {"taxable_sales": 500.0, "safe_balance": 1600.0}, -300.0),
    # The bank's cash is all in the safe, and the day is short.
    ([{"from_bank": 3000.0}], {"taxable_sales": 500.0, "safe_balance": 3900.0}, -600.0),
])
def test_a_store_that_counts_every_day_never_loses_a_real_short(before, count, real):
    figures, _, _ = _read(OPEN, *before, count)
    assert figures[len(before) + 1] == real


@pytest.mark.parametrize("opening, sales, deposit", [
    (1000.0, 20_000.0, 20_600.0), (10_000.0, 44_000.0, 50_000.0)])
def test_a_smaller_float_left_and_not_typed_is_no_loss(opening, sales, deposit):
    figures, uncounted, _ = _read(
        {"forward_balance": opening, "safe_balance": opening},
        {"taxable_sales": sales, "cash_deposit": deposit},
        {"taxable_sales": 100.0, "safe_balance": opening + sales - deposit + 100.0})
    assert (figures, uncounted) == ({0: 0.0, 2: 0.0}, [1])


@pytest.mark.parametrize("every, deposit, short", [(2, 950.0, -50.0), (7, 3200.0, -300.0)])
@pytest.mark.parametrize("first", [[], [{"forward_balance": 500.0, "safe_balance": 500.0},
                                        {"cash_deposit": 500.0}]])
def test_a_store_that_only_deposits_sees_every_short(first, every, deposit, short):
    """Never a safe typed, for a year; opening cash known or not."""
    span = [*[{"taxable_sales": 500.0}] * (every - 1),
            {"taxable_sales": 500.0, "cash_deposit": deposit}]
    times = 364 // every
    figures, _, _ = _read(*first, *span * times)
    assert [c for c in figures.values() if c] == [short] * times


def test_stores_that_count_every_open_day_against_the_real_figure():
    """Closed Sundays saved empty, a loss of up to 800 now and then."""
    for seed in range(300):
        rng = random.Random(seed)
        cash, specs, real = 1000.0, [OPEN], {0: 0.0}
        for n in range(1, 60):
            if n % 7 == 0:
                specs.append(rng.choice([{}, {"locked": True}]))
                continue
            sales = float(rng.randint(100, 3000))
            off = float(rng.randint(-800, 20)) if rng.random() < 0.15 else 0.0
            off = max(off, -cash)
            deposit = float(rng.choice([0, 0, rng.randint(0, int(cash))]))
            deposit = min(deposit, cash + sales + off - 1)
            cash += sales + off - deposit
            specs.append({"taxable_sales": sales, "cash_deposit": deposit, "safe_balance": cash})
            real[n] = off
        figures, _, _ = _read(*specs)
        assert figures == real, seed


def test_a_first_count_after_a_long_time_is_a_new_start():
    """Months with no count, then one: no made-up figure, and no month
    already past changes."""
    never = [{"taxable_sales": 500.0, "outside_cash_drops": 100.0}] * 60
    before = _read(*never)
    figures, uncounted, together = _read(*never, {"taxable_sales": 500.0, "safe_balance": 1000.0},
                                         {"taxable_sales": 200.0, "safe_balance": 1195.0})
    assert before[0] == {}
    assert figures == {60: 0.0, 61: -5.0}
    assert (uncounted, together) == (before[1], {})


def test_a_counted_short_always_counts():
    figures, uncounted, _ = _read(
        OPEN, {"taxable_sales": 500.0, "safe_balance": 100.0},
    )
    assert (figures, uncounted) == ({0: 0.0, 1: -1400.0}, [])


def test_an_empty_safe_that_balances_was_counted():
    """Everything goes to the bank every day; nobody locks a day."""
    figures, uncounted, _ = _read(
        {"taxable_sales": 900.0, "cash_deposit": 900.0},
        {"taxable_sales": 800.0, "cash_deposit": 795.0},
        {"taxable_sales": 700.0, "cash_deposit": 702.0},
    )
    assert (figures, uncounted) == ({0: 0.0, 1: -5.0, 2: 2.0}, [])


def test_an_always_short_store_with_an_empty_safe_still_sees_its_shorts():
    figures, uncounted, _ = _read(
        *({"taxable_sales": 500.0, "cash_deposit": 480.0} for _ in range(4)),
    )
    assert (figures, uncounted) == ({n: -20.0 for n in range(4)}, [])


def test_locked_with_the_cash_put_away_is_counted():
    figures, uncounted, _ = _read(
        OPEN, {"taxable_sales": 500.0, "cash_deposit": 1420.0, "locked": True},
    )
    assert (figures, uncounted) == ({0: 0.0, 1: -80.0}, [])


def test_a_closed_day_that_was_locked_empty_is_not_a_loss():
    figures, uncounted, _ = _read(
        OPEN, {"locked": True}, {"taxable_sales": 50.0, "safe_balance": 1050.0},
    )
    assert (figures, uncounted) == ({0: 0.0, 2: 0.0}, [1])


def test_a_first_day_nobody_counted_keeps_its_opening_cash():
    """The first day's typed opening cash is not handed on, so the next
    day opens at 0 and alone would be 1,000 over."""
    figures, uncounted, _ = _read(
        {"forward_balance": 1000.0, "taxable_sales": 100.0},
        {"forward_balance": 0.0, "taxable_sales": 50.0, "safe_balance": 1147.0},
    )
    assert (figures, uncounted) == ({1: -3.0}, [0])


@pytest.mark.parametrize("first", [{}, {"locked": True}, {"from_bank": 3000.0}])
def test_a_first_day_with_only_its_opening_cash_keeps_it(first):
    cash = 1050.0 + first.get("from_bank", 0.0)
    figures, _, _ = _read(
        {"forward_balance": 1000.0, **first},
        {"forward_balance": 0.0, "taxable_sales": 50.0, "safe_balance": cash})
    assert figures == {1: 0.0}
    figures, _, _ = _read(
        {"forward_balance": 1000.0, **first},
        {"forward_balance": 0.0, "taxable_sales": 50.0, "safe_balance": 1040.0})
    assert figures == {1: -10.0}


@pytest.mark.parametrize("empty", [{}, {"locked": True}])
def test_an_empty_row_never_decides_a_figure(empty):
    """A day saved with nothing on it, before the store's real first
    day, or before an opening cash typed by hand."""
    first = {"pinned": 1000, "taxable_sales": 500.0, "safe_balance": 1500.0}
    assert _read({"forward_balance": 0.0, **empty}, first)[0][1] == 0.0
    assert _read({"forward_balance": 0.0, **empty}, empty, first)[0][2] == 0.0
    monday = {"pinned": 800, "taxable_sales": 500.0, "safe_balance": 1300.0}
    assert _read(OPEN, empty, monday)[0][2] == _read(OPEN, monday)[0][1] == 0.0


def test_an_opening_cash_somebody_typed_after_a_forgotten_day():
    """The person corrected the opening cash by hand: nothing is lost
    and nothing is found."""
    figures, _, _ = _read(
        OPEN, {"taxable_sales": 500.0, "outside_cash_drops": 200.0},
        {"forward_balance": 1500.0, "taxable_sales": 100.0, "safe_balance": 1600.0},
    )
    assert sum(figures.values()) == 0.0


@pytest.mark.parametrize("before", [
    [{"checks_deposit": 900.0}],                        # left off here
    [{"from_bank": 5_000.0}, {"taxable_sales": 40.0}],
    [{}, {"pinned": 0}, {"from_bank": 700.0, "checks_deposit": 700.0, "pinned": 0}],
    [{"taxable_sales": 40.0}] * 40,
])
@pytest.mark.parametrize("locked", [True, False])
def test_the_book_taken_up_again_with_its_opening_cash_typed(before, locked):
    """Live, 2026-12-22: what the drawer held when the book was left
    came back as a five-figure profit weeks later."""
    again = {"pinned": 400, "taxable_sales": 100.0, "safe_balance": 501.0, "locked": locked}
    figures, _, together = _read(OPEN, *before, again, {"taxable_sales": 10.0, "safe_balance": 508.0})
    n = len(before) + 1
    assert {d: c for d, c in figures.items() if c} == {n: 1.0, n + 1: -3.0}
    assert not {n, n + 1} & set(together)


def test_an_opening_cash_typed_on_a_day_nobody_counted():
    """The count after it is measured from what was typed."""
    for day in ({"pinned": 400}, {"pinned": 400, "taxable_sales": 50.0}):
        count = {"taxable_sales": 100.0, "safe_balance": 498.0 + day.get("taxable_sales", 0)}
        figures, _, _ = _read(OPEN, {"taxable_sales": 700.0}, day, count)
        assert figures == {0: 0.0, 3: -2.0}


def test_typing_the_opening_cash_the_book_already_has_changes_nothing():
    days = [OPEN, {"taxable_sales": 500.0}]
    count = {"taxable_sales": 100.0, "safe_balance": 1590.0}
    assert _read(*days, count) == _read(*days, {**count, "pinned": 1000})


@pytest.mark.parametrize("pinned", [None, 1000])
def test_an_old_row_that_never_got_its_opening_cash(pinned):
    """Saved before the carry was stored: 0 is not a figure anybody
    typed, and the drawer's cash is no gain at the next count."""
    figures, uncounted, _ = _read(
        OPEN, {"forward_balance": 0.0, "taxable_sales": 500.0},
        {"taxable_sales": 100.0, "safe_balance": 1595.0, "pinned": pinned})
    assert (figures, uncounted) == ({0: 0.0, 2: -5.0}, [1])


@pytest.mark.parametrize("locked", [True, False])
def test_an_older_opening_cash_is_no_gain(locked):
    """An earlier day was corrected after this one was locked; it was
    unlocked again, or not."""
    days = _days({"forward_balance": 1200.0, "safe_balance": 1200.0},
                 {"taxable_sales": 500.0},
                 {"forward_balance": 1000.0, "safe_balance": 1700.0, "locked": locked})
    assert sum(settle(days).figures.values()) == 0


@pytest.mark.parametrize("opened, pinned, last", [
    (1000.0, 1005, 0.0), (1005.0, 1000, -5.0), (1005.0, 1005, -5.0),
])
def test_an_opening_cash_put_right_by_a_few_dollars(opened, pinned, last):
    """The forgotten day's 500 is still in the count, not a gain."""
    figures, _, together = _read(
        {"forward_balance": opened, "safe_balance": opened}, {"taxable_sales": 500.0},
        {"pinned": pinned, "taxable_sales": 100.0, "safe_balance": 1600.0})
    assert (figures, together) == ({0: 0.0, 2: last}, {2: [1]})


@pytest.mark.parametrize("fields, last", [
    ({"pinned": 1005}, 0.0),
    ({"forward_balance": 1000.0, "locked": True}, -5.0),
])
def test_a_few_dollars_after_many_forgotten_days(fields, last):
    """40 days of 40 are in the count, not a gain."""
    figures, _, _ = _read(
        {"forward_balance": 1005.0, "safe_balance": 1005.0},
        *[{"taxable_sales": 40.0}] * 40,
        {"taxable_sales": 100.0, "safe_balance": 2705.0 + last, **fields})
    assert figures == {0: 0.0, 41: last}


@pytest.mark.parametrize("fields", [{"pinned": 1005}, {"forward_balance": 1000.0, "locked": True}])
def test_a_figure_far_outside_both_readings_is_not_taken(fields):
    figures, _, _ = _read(
        OPEN, {"taxable_sales": 5000.0}, {"from_bank": 9000.0},
        {"taxable_sales": 100.0, "safe_balance": 7600.0, **fields})
    assert figures == {0: 0.0, 3: 0.0}


@pytest.mark.parametrize("days, safe, last", [(1, 1200.0, -305.0), (3, 2000.0, -505.0)])
def test_a_locked_shortage_stays_when_an_earlier_day_is_corrected(days, safe, last):
    figures, _, _ = _read(
        {"forward_balance": 1005.0, "safe_balance": 1005.0},
        *[{"taxable_sales": 500.0}] * days,
        {"forward_balance": 1000.0, "safe_balance": safe, "locked": True})
    assert figures == {0: 0.0, days + 1: last}


def test_a_locked_forgotten_day_that_never_got_its_opening_cash():
    figures, _, _ = _read(
        OPEN, {"forward_balance": 0.0, "taxable_sales": 500.0, "locked": True},
        {"taxable_sales": 100.0, "safe_balance": 1600.0})
    assert figures == {0: 0.0, 2: 0.0}


@pytest.mark.parametrize("locked", [True, False])
@pytest.mark.parametrize("bank, days, last", [
    (900.0, [{"taxable_sales": 100.0, "safe_balance": 1100.0}], 0.0),
    (5000.0, [{"taxable_sales": 100.0, "safe_balance": 1050.0}], -50.0),
    (5000.0, [{"taxable_sales": 100.0},
              {"forward_balance": 0.0, "taxable_sales": 50.0, "safe_balance": 850.0}], -300.0),
])
def test_a_stores_first_opening_cash_after_a_bank_only_day(bank, days, last, locked):
    first = {"forward_balance": 1000.0, "locked": locked, **days[0]}
    figures, _, _ = _read({"forward_balance": 0.0, "from_bank": bank}, first, *days[1:])
    assert figures[len(days)] == last


@pytest.mark.parametrize("empty", [[], [{}]])
def test_an_old_counted_row_that_never_got_its_opening_cash(empty):
    figures, _, _ = _read(
        OPEN, *empty, {"forward_balance": 0.0, "taxable_sales": 100.0, "safe_balance": 1098.0})
    assert figures[1 + len(empty)] == -2.0


def test_the_opening_cash_the_book_has_typed_after_many_forgotten_days():
    figures, _, _ = _read(OPEN, *[{"taxable_sales": 40.0}] * 40,
                          {"pinned": 1000, "taxable_sales": 100.0, "safe_balance": 1650.0})
    assert figures == {0: 0.0, 41: 0.0}


def test_two_forgotten_days_and_a_withdrawal_before_one_count():
    figures, uncounted, together = _read(
        OPEN, {"from_bank": 9_000.0},
        {"taxable_sales": 500.0, "outside_cash_drops": 200.0},
        {"taxable_sales": 100.0, "safe_balance": 1601.0},
    )
    assert figures == {0: 0.0, 3: 1.0}
    assert uncounted == [1, 2]
    assert together == {3: [2]}


def _random_store(rng):
    """Every dollar entered, some counts forgotten, any size of
    difference. Returns the days and the real over / short of them all."""
    top = rng.choice([200, 500, 5_000, 40_000])
    off_top = rng.choice([9, 50, 300])
    cash = rng.randint(200, 60_000) * 100
    specs = [{"forward_balance": cash / 100, "safe_balance": cash / 100}]
    real = 0
    days = rng.randint(3, 60)
    for n in range(days):
        spec = {"taxable_sales": float(rng.randint(1, top))}
        if rng.random() < 0.3:
            spec["from_bank"] = float(rng.randint(1, 90) * 100)
        cash += round(100 * sum(spec.values()))
        checks = rng.choice([0, 0, rng.randint(0, cash // 100)])
        spec["checks_deposit"] = float(checks)
        cash -= checks * 100
        off = rng.randint(-off_top * 100, off_top * 100) if rng.random() < 0.4 else 0
        off = max(off, -cash)
        cash += off
        real += off
        drop = rng.choice([0, 0, rng.randint(0, cash // 100)])
        spec["outside_cash_drops"] = float(drop)
        spec["locked"] = rng.random() < 0.5
        # The last day is counted, and never with nothing left.
        if n == days - 1:
            drop = 0
            spec["outside_cash_drops"] = 0.0
            cash += 100
            real += 100
        if n == days - 1 or rng.random() < 0.8:
            spec["safe_balance"] = (cash - drop * 100) / 100
        specs.append(spec)
    return specs, real


def test_random_stores_add_up_to_what_was_really_over_or_short():
    for seed in range(600):
        specs, real = _random_store(random.Random(seed))
        figures, _, _ = _read(*specs)
        assert round(sum(figures.values()) * 100) == real, seed


def test_random_stores_a_typed_opening_cash_never_makes_a_figure_bigger():
    """Whatever is typed, and however long the days before it waited."""
    for seed in range(300):
        rng = random.Random(seed)
        specs, _ = _random_store(rng)
        for n in rng.sample(range(1, len(specs)), min(3, len(specs) - 1)):
            specs[n]["pinned"] = rng.choice([0, rng.randint(1, 60_000)])
        days = _days(*specs)
        whole = settle(days)
        carry = 0
        for n, r in enumerate(days):
            if n and r.safe_balance_cents:
                if r.forward_balance_cents != carry and r.forward_balance_override_cents is not None:
                    assert abs(whole.figures[r.report_date]) <= abs(r.over_short_cents), seed
                # Read from any day whose safe was typed, it is the same.
                late = settle(days[n:]).between(r.report_date + timedelta(days=1), date.max)
                assert late.figures == whole.between(
                    r.report_date + timedelta(days=1), date.max).figures, seed
            if r.safe_balance_cents or r.outside_cash_drops_cents or r.cash_deposit_cents:
                carry = (r.safe_balance_cents or 0) + (r.outside_cash_drops_cents or 0)
            assert settle(days[:n + 1]).figures == whole.between(D, r.report_date).figures, seed


def test_random_stores_a_day_already_past_never_changes():
    """Whatever is entered later, and wherever the reading starts."""
    for seed in range(200):
        days = _days(*_random_store(random.Random(seed))[0])
        whole = settle(days)
        for cut in range(1, len(days)):
            sofar = settle(days[:cut])
            last = days[cut - 1].report_date
            now = whole.between(D, last)
            assert (sofar.figures, sofar.uncounted) == (now.figures, now.uncounted), seed
            typed = [n for n in range(cut) if days[n].safe_balance_cents]
            late = settle(days[max(typed, default=0):])
            start = days[cut].report_date
            assert late.between(start, date.max).figures == whole.between(start, date.max).figures, seed

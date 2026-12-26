"""A number no other call in this test run gets, for a name that must
be the only one (a login, a store's slug, a file).

Never the clock: on Windows it stands still for up to 16 ms, so two
rows made one after the other got the same name and another test
failed at every run (2026-12-26)."""
import itertools
import time

_numbers = itertools.count(time.time_ns() // 1_000_000)


def unique() -> int:
    return next(_numbers)

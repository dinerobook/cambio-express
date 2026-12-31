"""A store with no fuel grade at all, not even the ready-made ones
(``api/Modules/Fuel/Services/ready_grades.py``): what a store is that
deleted them, and what one was that made its own by hand before
2026-12-29. A test that adds "001" itself starts here."""
from api.Modules.Fuel.Models import FuelGrade
from api.Modules.Fuel.Services.ready_grades import REMOVED
from tests._app import db


def no_grades(store_id):
    db.session.add(FuelGrade(
        store_id=store_id, code=REMOVED, name=REMOVED, kind=REMOVED,
    ))
    db.session.commit()

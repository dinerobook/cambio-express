"""Test-only: one department put on a Daily book line, with the sign it
usually has there (``None``: where its type says)."""
from api.Modules.StoreBook.Services.accounts import ADD, SUBTRACT, target_columns
from api.Modules.StoreBook.Services.department_line import place_departments


def place_department(db, store_id, dept, line, *, user_id):
    out = target_columns(db, store_id).get(str(line)) == "tenders"
    return place_departments(db, store_id, [{
        "department_id": int(dept.id), "line": line,
        "effect": SUBTRACT if out else ADD,
    }], user_id=user_id)

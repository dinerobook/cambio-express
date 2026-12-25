"""The five department types a person picks from (owner, 2026-12-23).

Pinned:
* every database starts with them; the migration spells the same rows
  out and imports no application code;
* a store reads them with the rules behind them, for its form;
* no page changes them any more: the superadmin's Department types page,
  its routes and its staff box are gone, and a role that held the box
  still opens.
"""
from __future__ import annotations

import ast
import importlib.util
import pathlib
from collections import Counter

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin

TYPES = "/api/v2/superadmin/department-types"
GROUPS = "/api/v2/superadmin/department-type-groups"
STORE_TYPES = "/api/v2/dayclose/department-types"

_MIGRATION = (
    pathlib.Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "b6e3a9d1c7f4_department_five_types.py"
)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_list_starts_with_the_five_types(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    answer = client.get(STORE_TYPES, headers=h).json()
    groups = answer["groups"]
    assert [(g["key"], g["name"]) for g in groups] == [
        ("merchandise", "Merchandise"), ("lottery", "Lottery"),
        ("services", "Service"), ("fuel", "Fuel"),
        ("misc", "Misc (Other Income)"),
    ]
    assert groups[3]["example"] == "Gas and diesel"
    assert Counter(t["group_key"] for t in answer["types"]) == {
        "merchandise": 1, "lottery": 4, "services": 9, "fuel": 1, "misc": 1,
    }


def test_the_migration_seeds_the_groups_the_code_lists():
    from api.Modules.DayClose.Models import DEFAULT_TYPE_GROUPS
    text = _MIGRATION.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("api"), node.module
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith("api") for a in node.names)
    spec = importlib.util.spec_from_file_location("dtgroups_migration", _MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module._FIVE == DEFAULT_TYPE_GROUPS


def test_nobody_changes_them_from_a_page(client, test_store_id):  # noqa: ARG001
    sa = _h(login_superadmin(client))
    for url in (TYPES, GROUPS):
        assert client.get(url, headers=sa).status_code == 404
        assert client.post(url, headers=sa, json={"name": "X"}).status_code == 404
        assert client.put(f"{url}/1", headers=sa, json={"name": "X"}).status_code == 404
        assert client.delete(f"{url}/1", headers=sa).status_code == 404


def test_a_team_role_that_held_the_box_still_opens(client, test_store_id):  # noqa: ARG001
    from api.Modules.Staff.Models import StaffRole, StaffRoleGrant
    from api.Modules.Staff.Services.areas import STAFF_AREAS
    assert "sa_department_types" not in STAFF_AREAS
    with db_session():
        role = StaffRole(name="Types")
        db.session.add(role)
        db.session.flush()
        for area in ("sa_department_types", "sa_starter_lines"):
            db.session.add(StaffRoleGrant(role_id=role.id, area=area, action="read"))
        db.session.commit()
        rid = role.id
    r = client.get(f"/api/v2/superadmin/staff-roles/{rid}", headers=_h(login_superadmin(client)))
    assert r.status_code == 200, r.text
    assert "sa_starter_lines" in r.text and "sa_department_types" not in r.text

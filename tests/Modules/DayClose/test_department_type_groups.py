"""Department type groups: the headings the types sit under are the
superadmin's list too (owner, 2026-12-14: "superadmin khud group bana
aur badal sake").

Pinned:
* every database starts with the six answers to "What is this
  department?" (owner, 2026-12-23); the migration spells the same rows
  out and imports no application code;
* the superadmin adds, renames, orders and deletes groups (audited);
  a rename keeps the key, so no type moves; a group with a type in it
  cannot be deleted; a type can only be put in a group that exists;
* a store reads the groups with the types, for its picker; no store
  login changes them.
"""
from __future__ import annotations

import ast
import importlib.util
import pathlib

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin

TYPES = "/api/v2/superadmin/department-types"
GROUPS = "/api/v2/superadmin/department-type-groups"
STORE_TYPES = "/api/v2/dayclose/department-types"

_MIGRATION = (
    pathlib.Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "e4b9c7a1d3f6_department_one_question.py"
)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _sa(client):
    return _h(login_superadmin(client))


def _groups(client, headers, url=TYPES):
    return client.get(url, headers=headers).json()["groups"]


def test_the_list_starts_with_the_six_answers(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    groups = _groups(client, h, STORE_TYPES)
    assert [(g["key"], g["name"]) for g in groups] == [
        ("merchandise", "Store sales"), ("fuel", "Gas"),
        ("lottery", "Lottery or Lotto sold"),
        ("lottery_paid", "Lottery or Lotto prizes paid"),
        ("services", "Money for others"), ("fees", "Fees we keep"),
    ]
    assert groups[3]["example"] == "You paid a winner"
    counts = {g["key"]: g["type_count"] for g in groups}
    assert counts == {
        "merchandise": 3, "fuel": 1, "lottery": 2, "lottery_paid": 2,
        "services": 4, "fees": 4,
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
    assert tuple(
        (key, name, example, order)
        for key, _before, name, example, order in module._ANSWERS
    ) == DEFAULT_TYPE_GROUPS


def test_the_superadmin_adds_renames_and_deletes_a_group(client, test_store_id):
    from api.Modules.Audit.Models import SuperadminAuditLog
    sa = _sa(client)
    made = client.post(GROUPS, headers=sa, json={"name": "Car care"})
    assert made.status_code == 201, made.text
    group = made.json()["group"]
    assert group["key"] == "car_care" and group["type_count"] == 0
    assert _groups(client, sa)[-1]["key"] == "car_care"  # a new group goes last
    # Same name twice is refused, whatever the case.
    assert client.post(GROUPS, headers=sa, json={"name": "car CARE"}).status_code == 409

    # A type goes in it; a store sees both at once.
    typ = client.post(TYPES, headers=sa, json={"name": "Car wash", "group_key": "car_care"})
    assert typ.status_code == 201, typ.text
    h = _h(login_admin(client, test_store_id))
    store_groups = {g["key"]: g for g in _groups(client, h, STORE_TYPES)}
    assert store_groups["car_care"]["type_count"] == 1

    # A rename keeps the key, so the type stays in it.
    renamed = client.put(f"{GROUPS}/{group['id']}", headers=sa, json={"name": "Car wash & care"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["group"] == {**group, "name": "Car wash & care", "type_count": 1}

    # A group with a type in it is not deleted.
    refused = client.delete(f"{GROUPS}/{group['id']}", headers=sa)
    assert refused.status_code == 409 and "1 type" in refused.json()["detail"]
    type_id = typ.json()["type"]["id"]
    assert client.put(f"{TYPES}/{type_id}", headers=sa,
                      json={"group_key": "services"}).status_code == 200
    assert client.delete(f"{GROUPS}/{group['id']}", headers=sa).status_code == 200
    assert "car_care" not in {g["key"] for g in _groups(client, sa)}

    with db_session():
        actions = [r.action for r in db.session.query(SuperadminAuditLog).filter(
            SuperadminAuditLog.action.like("%department_type_group%"),
        ).order_by(SuperadminAuditLog.id)]
    assert actions == [
        "create_department_type_group", "update_department_type_group",
        "delete_department_type_group",
    ]


def test_the_superadmin_orders_the_groups(client, test_store_id):  # noqa: ARG001
    sa = _sa(client)
    groups = _groups(client, sa)
    ids = [g["id"] for g in groups]
    new_order = [ids[2], *ids[:2], *ids[3:]]  # Lottery first
    moved = client.put(GROUPS, headers=sa, json={"ids": new_order})
    assert moved.status_code == 200, moved.text
    assert [g["id"] for g in moved.json()["groups"]] == new_order
    assert _groups(client, sa)[0]["key"] == "lottery"
    # An order that leaves a group out (or repeats one) is refused.
    assert client.put(GROUPS, headers=sa, json={"ids": new_order[:-1]}).status_code == 409
    assert client.put(GROUPS, headers=sa,
                      json={"ids": [*new_order[:-1], new_order[0]]}).status_code == 409


def test_a_type_needs_a_group_that_exists(client, test_store_id):  # noqa: ARG001
    sa = _sa(client)
    resp = client.post(TYPES, headers=sa, json={"name": "Propane", "group_key": "gas"})
    assert resp.status_code == 422
    assert "Unknown group" in resp.text


def test_no_store_login_changes_the_groups(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.post(GROUPS, headers=h, json={"name": "Mine"}).status_code == 403
    gid = _groups(client, h, STORE_TYPES)[0]["id"]
    assert client.put(f"{GROUPS}/{gid}", headers=h, json={"name": "Mine"}).status_code == 403
    assert client.delete(f"{GROUPS}/{gid}", headers=h).status_code == 403

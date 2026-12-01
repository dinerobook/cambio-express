"""The SPA draws the staff role editor from its own copy of the staff
areas: which boxes each area has (``RESOURCE_ACTIONS`` in
``frontend/src/lib/permissions.ts``), its label and its group
(``frontend/src/components/PermissionMatrixTable.tsx``). A new area
added to ``STAFF_AREAS`` without them would show the wrong boxes, or
none, so these stay the same as the server's list."""
from __future__ import annotations

import re
from pathlib import Path

from api.Modules.Staff.Services.areas import PAGE, STAFF_AREA_GROUPS, STAFF_AREAS

_SPA = Path(__file__).resolve().parents[3] / "frontend" / "src"


def _read(rel: str) -> str:
    return (_SPA / rel).read_text(encoding="utf-8")


def test_the_spa_knows_each_areas_boxes():
    src = _read("lib/permissions.ts")
    spa = {
        area: re.findall(r'"(\w+)"', actions)
        for area, actions in re.findall(r"^\s+(sa_\w+): \[([^\]]*)\]", src, re.M)
    }
    server = {a: list(v) for a, v in STAFF_AREAS.items() if tuple(v) != PAGE}
    assert spa == server


def test_every_area_has_a_label_and_a_group_in_server_order():
    src = _read("components/PermissionMatrixTable.tsx")
    labels = set(re.findall(r'^\s+(sa_\w+): "perm\.sa_\w+",', src, re.M))
    assert labels == set(STAFF_AREAS)
    spa_order = re.findall(r'^\s+"(sa_\w+)",$', src, re.M)
    server_order = [a for _g, areas in STAFF_AREA_GROUPS for a, _x in areas]
    assert spa_order == server_order

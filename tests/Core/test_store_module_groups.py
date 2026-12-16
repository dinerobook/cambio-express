"""Every store switch and permission area sits in one sidebar part.

The superadmin store page shows a store's switches and permissions
in tabs (MSB, Retail, Money, Store, Emails) read from
``STORE_MODULE_GROUPS`` in ``frontend/src/lib/storeModules.ts``. A key
that no group lists falls into Store, so a new MSB switch (as
``ach_auto_reconcile`` did) quietly shows in the wrong tab. These
tests read the TypeScript file and fail when a key the server
declares is missing, listed twice, or no longer declared.
"""
from __future__ import annotations

import re
from pathlib import Path

from api.Core.Bootstrap import DEFAULT_FEATURE_FLAGS
from api.Core.Permissions import RBAC_RESOURCES

_TS = Path(__file__).resolve().parents[2] / "frontend/src/lib/storeModules.ts"


def _groups() -> dict[str, dict[str, list[str]]]:
    src = _TS.read_text(encoding="utf-8")
    body = src.split("STORE_MODULE_GROUPS: StoreModuleGroup[] = [", 1)[1]
    body = body.split("\n];", 1)[0]
    out: dict[str, dict[str, list[str]]] = {}
    for block in re.findall(r"\{(.*?)\n  \}", body, flags=re.S):
        key = re.search(r'key:\s*"(\w+)"', block)
        assert key, block
        lists = {}
        for kind in ("resources", "features"):
            m = re.search(kind + r":\s*\[(.*?)\]", block, flags=re.S)
            assert m, (key.group(1), kind)
            lists[kind] = re.findall(r'"(\w+)"', m.group(1))
        out[key.group(1)] = lists
    return out


def _listed(kind: str) -> list[str]:
    return [k for g in _groups().values() for k in g[kind]]


def test_the_file_reads_as_five_groups():
    assert list(_groups()) == ["msb", "retail", "money", "store", "emails"]


def test_every_declared_switch_is_in_exactly_one_group():
    declared = [key for key, _label, _desc, _default in DEFAULT_FEATURE_FLAGS]
    listed = _listed("features")
    missing = sorted(set(declared) - set(listed))
    twice = sorted({k for k in listed if listed.count(k) > 1})
    assert missing == [], f"add to a group in storeModules.ts: {missing}"
    assert twice == []


def test_every_group_switch_is_still_declared():
    declared = {key for key, _label, _desc, _default in DEFAULT_FEATURE_FLAGS}
    assert sorted(set(_listed("features")) - declared) == []


def test_every_permission_area_is_in_exactly_one_group():
    listed = _listed("resources")
    missing = sorted(set(RBAC_RESOURCES) - set(listed))
    twice = sorted({k for k in listed if listed.count(k) > 1})
    stale = sorted(set(listed) - set(RBAC_RESOURCES))
    assert missing == [], f"add to a group in storeModules.ts: {missing}"
    assert twice == []
    assert stale == []


def test_permanent_features_have_no_switch_in_any_group():
    from api.Modules.Billing.Services.feature_flags import PERMANENT_FLAG_KEYS
    groups = _groups()
    for g in groups.values():
        assert not set(g["features"]) & PERMANENT_FLAG_KEYS
    assert "batches" in groups["msb"]["resources"]

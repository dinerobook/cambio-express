"""Money-transfer company list resolution.

Per CLAUDE.md, the canonical money-transfer companies (Intermex,
Maxi, Barri) are the historical default. Stores can customise the
set via the `Store.companies` CSV column — `store_mt_companies`
is the only function that should read that column. Routes,
templates, and reports go through it so adding a new company is
one config change rather than a code change.

  - `DEFAULT_MT_COMPANIES` — list[str] used when a store has an
    empty / blank `Store.companies` value. Existing stores keep
    working the moment the migration lands, new stores get a
    sensible default on signup.
  - `store_mt_companies(store)` — split the CSV, strip whitespace,
    drop empties. Returns a fresh list every call so callers can
    mutate without affecting the default.

Since the Settings "Money transfer companies" section landed, the
roster also carries an enabled/disabled toggle per company: the
`Store.companies_disabled` CSV holds the subset of the roster that's
toggled OFF. A disabled company keeps its historical data (the
MT-summary rows still reference it by name) but is hidden from the
daily book's breakdown and the transfer form.

Money orders are a third per-company setting: not every provider
sells them, so `Store.companies_money_orders_off` holds the subset of
the roster that does NOT. Empty means every company sells them (the
default, so the daily book's Money orders tab is unchanged until a
store switches a company off). `store_money_order_companies` is the
active roster minus that subset. `Store.money_order_charges` (JSON)
holds what each company charges the store per money order, which the
Monthly P&L takes off the money order fees
(`store_money_order_charges`).

Which other services each company handles (money transfers, bill
payments, top-ups, recharges) is the fourth: `Store.mt_company_settings`
(JSON, ``{lower-cased name: {"services_off": [service, ...]}}``) holds
the services a company does NOT handle. NULL or a missing company
means it handles every service, so a store sees no change until it
switches one off (owner, 2026-12-14). `store_service_companies` is the
list the daily book's Services tabs and the transfer form show.

Pure functions — no DB writes, no I/O. The write path goes through
`update_store_info` (Admin Services), which encodes via
`encode_mt_companies` below.
"""
import json
from typing import Any


# Default money-transfer companies for a fresh store.
DEFAULT_MT_COMPANIES: list[str] = ["Intermex", "Maxi", "Barri"]

# Roster limits. Company names land in MoneyTransferSummary.company
# (String(40)) so the per-name cap must not exceed that column.
MAX_MT_COMPANIES = 20
MAX_MT_COMPANY_NAME_LEN = 40
# The transfer form picks its company from this roster, and
# Transfer.company is String(30), so a NEW name is capped at 30.
# A longer name already on a store's roster stays valid (saving
# Settings must never fail on a name the store already had).
MAX_TRANSFER_COMPANY_NAME_LEN = 30


def _split_csv(raw: Any) -> list[str]:
    return [c.strip() for c in str(raw or "").split(",") if c.strip()]


def store_mt_company_roster(store: Any) -> list[tuple[str, bool]]:
    """The store's full company roster as ``(name, enabled)`` pairs,
    in roster order. Falls back to `DEFAULT_MT_COMPANIES` (all
    enabled unless individually disabled) when the store is None or
    `Store.companies` is empty — same fallback contract as
    `store_mt_companies`. This is the Settings read shape.
    """
    roster = _split_csv(getattr(store, "companies", None) if store else None)
    if not roster:
        roster = list(DEFAULT_MT_COMPANIES)
    disabled = {
        c.lower()
        for c in _split_csv(
            getattr(store, "companies_disabled", None) if store else None
        )
    }
    return [(name, name.lower() not in disabled) for name in roster]


def store_mt_companies(store: Any) -> list[str]:
    """The ACTIVE list of money-transfer companies for a store —
    the roster minus any toggled-off names. This is what the daily
    book breakdown and the transfer form consume.

    Falls back to `DEFAULT_MT_COMPANIES` when:
      - `store` is None (defensive — superadmin views, edge cases)
      - `Store.companies` is empty / whitespace-only

    Returns a fresh list every call, so callers can mutate freely.
    """
    return [name for name, enabled in store_mt_company_roster(store) if enabled]


def _money_orders_off(store: Any) -> set[str]:
    return {
        c.lower()
        for c in _split_csv(
            getattr(store, "companies_money_orders_off", None) if store else None
        )
    }


def store_mt_company_money_orders(store: Any) -> dict[str, bool]:
    """``{name: sells_money_orders}`` for every company on the roster
    (enabled or not). The Settings read shape, beside
    `store_mt_company_roster`."""
    off = _money_orders_off(store)
    return {
        name: name.lower() not in off
        for name, _enabled in store_mt_company_roster(store)
    }


def store_money_order_companies(store: Any) -> list[str]:
    """The ACTIVE companies that sell money orders, in roster order —
    the companies the daily book's Money orders tab lists."""
    off = _money_orders_off(store)
    return [c for c in store_mt_companies(store) if c.lower() not in off]


def store_money_order_charges(store: Any) -> dict[str, float]:
    """``{company: dollars}`` — what each company charges the store per
    money order (`Store.money_order_charges` JSON). Keys are lower-cased
    so a lookup survives a re-cased roster name. Bad or missing JSON
    reads as no charges: this feeds a report, never a save."""
    raw = getattr(store, "money_order_charges", None) if store else None
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, float] = {}
    for name, value in data.items():
        try:
            charge = round(float(value), 4)
        except (TypeError, ValueError):
            continue
        if charge > 0:
            out[str(name).strip().lower()] = charge
    return out


def encode_money_order_charges(
    entries: list[Any], existing: dict[str, float],
) -> str | None:
    """The ``money_order_charges`` JSON for a Settings payload. An entry
    whose ``money_order_charge`` is missing (None) keeps the store's
    saved charge, so a client that predates the field cannot wipe it;
    0 clears it. ``None`` (NULL) when no company has a charge."""
    out: dict[str, float] = {}
    for e in entries:
        if isinstance(e, dict):
            name, charge = e.get("name"), e.get("money_order_charge")
        else:
            name = getattr(e, "name", None)
            charge = getattr(e, "money_order_charge", None)
        name = str(name or "").strip()
        if not name:
            continue
        if charge is None:
            charge = existing.get(name.lower(), 0)
        if float(charge) < 0:
            raise ValueError("A money order charge cannot be negative.")
        if float(charge) > 0:
            out[name] = round(float(charge), 4)
    return json.dumps(out, sort_keys=True) if out else None


def encode_mt_money_orders_off(entries: list[Any]) -> str:
    """The ``companies_money_orders_off`` CSV for a Settings payload:
    the names whose ``money_orders`` is False (missing = True). Call
    after `encode_mt_companies` has validated the same entries."""
    off: list[str] = []
    for e in entries:
        if isinstance(e, dict):
            name, sells = e.get("name"), e.get("money_orders", True)
        else:
            name, sells = getattr(e, "name", None), getattr(e, "money_orders", True)
        if not bool(sells):
            off.append(str(name or "").strip())
    return ",".join(n for n in off if n)


def encode_mt_companies(
    entries: list[Any], existing: list[str] | None = None,
) -> tuple[str, str]:
    """Validate + encode the Settings payload (a list of objects with
    ``name`` + ``enabled``) into the two CSV columns
    ``(companies, companies_disabled)``. Raises ValueError with an
    operator-readable message on bad input.

    Rules:
      - 1..MAX_MT_COMPANIES companies on the roster
      - names trimmed, non-empty, ≤MAX_MT_COMPANY_NAME_LEN chars;
        a name not in ``existing`` (the store's saved roster) is
        new and must also fit MAX_TRANSFER_COMPANY_NAME_LEN, so the
        transfer form can save it
      - no commas in a name (CSV encoding)
      - no case-insensitive duplicates
    An all-disabled roster is allowed — the daily book + transfer
    form show their empty states until something is re-enabled.
    """
    names: list[str] = []
    disabled: list[str] = []
    seen: set[str] = set()
    known = {n.lower() for n in (existing or [])}
    for e in entries:
        name = str(getattr(e, "name", None) or (
            e.get("name") if isinstance(e, dict) else ""
        ) or "").strip()
        enabled = bool(getattr(e, "enabled", None) if not isinstance(e, dict)
                       else e.get("enabled", True))
        if not name:
            raise ValueError("Company names cannot be empty.")
        if len(name) > MAX_MT_COMPANY_NAME_LEN:
            raise ValueError(
                f"Company name {name!r} is too long "
                f"(max {MAX_MT_COMPANY_NAME_LEN} characters)."
            )
        if (len(name) > MAX_TRANSFER_COMPANY_NAME_LEN
                and name.lower() not in known):
            raise ValueError(
                f"Company name {name!r} is too long "
                f"(max {MAX_TRANSFER_COMPANY_NAME_LEN} characters)."
            )
        if "," in name:
            raise ValueError("Company names cannot contain commas.")
        key = name.lower()
        if key in seen:
            raise ValueError(f"Duplicate company {name!r}.")
        seen.add(key)
        names.append(name)
        if not enabled:
            disabled.append(name)
    if not names:
        raise ValueError("Keep at least one money-transfer company.")
    if len(names) > MAX_MT_COMPANIES:
        raise ValueError(
            f"At most {MAX_MT_COMPANIES} companies are supported."
        )
    return ",".join(names), ",".join(disabled)


# The services a company can be switched off for, besides money
# orders (which keep their own column, above). ``transfer`` is the
# money transfer itself: off hides the company from the transfer form
# and the daily book's Money transfer tab.
COMPANY_SERVICES: tuple[str, ...] = (
    "transfer", "bill_payment", "top_up", "recharge",
)


def _company_settings(store: Any) -> dict[str, dict[str, Any]]:
    """The parsed ``mt_company_settings`` JSON, keyed by lower-cased
    company name. Bad or missing JSON reads as no settings, so a
    company handles every service (the default)."""
    raw = getattr(store, "mt_company_settings", None) if store else None
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(k).strip().lower(): v
        for k, v in data.items() if isinstance(v, dict)
    }


def store_company_agent_numbers(store: Any) -> dict[str, str]:
    """``{lower-cased name: agent number}`` for companies that have
    one (Settings → Money services)."""
    out: dict[str, str] = {}
    for name, settings in _company_settings(store).items():
        number = str(settings.get("agent_number") or "").strip()
        if number:
            out[name] = number
    return out


def store_company_services_off(store: Any) -> dict[str, set[str]]:
    """``{lower-cased name: services it does NOT handle}``, only for
    companies that switched something off."""
    out: dict[str, set[str]] = {}
    for name, settings in _company_settings(store).items():
        off = {
            str(s) for s in (settings.get("services_off") or [])
            if str(s) in COMPANY_SERVICES
        }
        if off:
            out[name] = off
    return out


def store_company_services(store: Any) -> dict[str, dict[str, bool]]:
    """``{name: {service: handles}}`` for every company on the roster
    (enabled or not). The Settings read shape."""
    off = store_company_services_off(store)
    return {
        name: {svc: svc not in off.get(name.lower(), set())
               for svc in COMPANY_SERVICES}
        for name, _enabled in store_mt_company_roster(store)
    }


def store_service_companies(store: Any, service: str) -> list[str]:
    """The ACTIVE companies that handle ``service``, in roster order.
    ``money_order`` reads the money orders switch; the rest read
    ``mt_company_settings``. A day that already has figures for a
    company keeps showing it: that union is the caller's (the daily
    book adds the companies saved that day)."""
    if service == "money_order":
        return store_money_order_companies(store)
    off = store_company_services_off(store)
    return [
        c for c in store_mt_companies(store)
        if service not in off.get(c.lower(), set())
    ]


def store_transfer_companies(store: Any) -> list[str]:
    """The companies the transfer form and the batch form offer: the
    active roster minus those switched off for money transfers."""
    return store_service_companies(store, "transfer")


def encode_mt_company_settings(
    entries: list[Any], existing: Any,
) -> str | None:
    """The ``mt_company_settings`` JSON for a Settings payload. An
    entry whose ``services`` or ``agent_number`` is missing (None)
    keeps the company's saved value, so a client that predates the
    field cannot wipe it. A company no longer on the roster is dropped. ``None``
    (NULL) when nothing is set: every company handles everything."""
    saved = _company_settings(existing)
    out: dict[str, dict[str, Any]] = {}
    for e in entries:
        if isinstance(e, dict):
            name, services = e.get("name"), e.get("services")
            agent = e.get("agent_number")
        else:
            name, services = getattr(e, "name", None), getattr(e, "services", None)
            agent = getattr(e, "agent_number", None)
        name = str(name or "").strip()
        if not name:
            continue
        settings = dict(saved.get(name.lower(), {}))
        if services is not None:
            if not isinstance(services, dict):
                services = services.model_dump()
            settings["services_off"] = sorted(
                svc for svc in COMPANY_SERVICES
                if services.get(svc, True) is False
            )
        if not settings.get("services_off"):
            settings.pop("services_off", None)
        if agent is not None:
            settings["agent_number"] = str(agent).strip()[:30]
        if not settings.get("agent_number"):
            settings.pop("agent_number", None)
        if settings:
            out[name.lower()] = settings
    return json.dumps(out, sort_keys=True) if out else None

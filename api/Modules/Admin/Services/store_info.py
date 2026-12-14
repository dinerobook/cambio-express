"""Store-info update Service.

Mirrors the legacy admin-settings store tab's POST handler:
mutate the editable fields on the Store row, leave
slug/plan/billing/retention server-managed.
"""
from sqlalchemy.orm import Session

from api.Core.Clock import TIMEZONE_CHOICES as _CANONICAL_TIMEZONES
from api.Modules.Admin.Models import Store
from typing import Any


# Whitelist of fields the admin tab can write. Slug + billing +
# retention fields stay out of this list — they're managed by
# superadmin / the Stripe webhook.
EDITABLE_STORE_FIELDS: tuple[str, ...] = (
    "name", "email", "phone",
    # The US address parts (api/Core/Address.py), checked together.
    "address", "address_line2", "city", "state", "zip_code",
    "federal_tax_rate", "sales_tax_rate",
    # Receipt customization — see ``Tenancy.Models.Store`` for the
    # per-field copy. Cleared by an empty string ("" wipes the
    # logo / footer / tax-id back to the default layout).
    "receipt_logo_url", "receipt_footer", "receipt_tax_id",
    # IANA timezone. Empty string == "unset, fall back to the
    # next layer of the per-request render chain (user.timezone
    # → store.timezone → browser default)".
    "timezone",
    # Weekly business hours — validated via
    # ``Services.store_hours.validate_hours_payload``.
    "store_hours",
    # Opt-in toggle: gate transfer create / update when current
    # store-local time is outside the configured open window.
    # Default False on the column; flips on from the Settings
    # page only.
    "enforce_business_hours",
    # Anti-buddy-punching gate on the time-clock punch flow.
    # When True, every clock-in / clock-out requires a fresh
    # WebAuthn assertion from the roster member's registered
    # passkey (Windows Hello / Touch ID / Face ID / hardware
    # key). Roster members register via the admin credentials
    # page first.
    "timeclock_require_passkey",
    # Geofence gate. ``timeclock_require_geofence`` is the
    # toggle; the lat/lng/radius columns store the pinned
    # location + tolerance the server checks at punch time.
    "timeclock_geofence_lat",
    "timeclock_geofence_lng",
    "timeclock_geofence_radius_m",
    "timeclock_require_geofence",
    # Lateness threshold (store-local minutes) for the
    # "Late by Xm" pill on the payroll history view.  Default 5.
    "timeclock_late_minutes_threshold",
    "legal_name",
    "ein",
    "business_address",
    # Money-transfer company roster + per-company enable toggle.
    # Virtual field: the payload is a list of {name, enabled} rows
    # encoded into the ``companies`` + ``companies_disabled`` CSV
    # columns via ``encode_mt_companies`` (Transfers Services) —
    # there is no ``mt_companies`` column on Store.
    "mt_companies",
    # The transfer form's country picker, in order. A list of names
    # encoded into the ``transfer_countries`` CSV column via
    # ``encode_transfer_countries`` (Transfers Services).
    "transfer_countries",
)


# Allowed timezone writes from the settings dropdown — canonical
# list plus "" (explicit clear → fall back through user → store →
# browser per the render chain).
ALLOWED_TIMEZONES: tuple[str, ...] = ("",) + _CANONICAL_TIMEZONES


def update_store_info(
    db: Session, store: Store, fields: dict[str, Any],
) -> Store:
    """Apply `fields` to the Store row, restricted to
    EDITABLE_STORE_FIELDS. Raises ValueError if the caller
    passes an unknown key (defensive — Pydantic should already
    have rejected it via extra=forbid).

    Caller commits.
    """
    # Lazy import — keeps the validation logic colocated with its
    # tests but out of the module-load critical path.
    from api.Modules.Admin.Services.store_hours import (
        validate_hours_payload,
    )
    from api.Core.Address import ADDRESS_PARTS, update_address
    # The address parts are checked as one address (a state on the
    # USPS list, a 5 or 9 digit ZIP); AddressError is a ValueError,
    # so the controller answers 422 with its sentence.
    sent = {k: fields[k] for k in ADDRESS_PARTS if k in fields}
    if sent:
        update_address(store, **sent)
    fields = {k: v for k, v in fields.items() if k not in ADDRESS_PARTS}
    for k, v in fields.items():
        if k not in EDITABLE_STORE_FIELDS:
            raise ValueError(f"Field {k!r} is not admin-editable")
        if v is None:
            continue
        if k == "timezone" and v not in ALLOWED_TIMEZONES:
            # Strict whitelist — keeps a hand-edited POST from
            # writing a bogus tz string that the rendering layer
            # would silently swallow.
            raise ValueError(
                f"Timezone {v!r} is not in the allowed list."
            )
        if k == "store_hours":
            # Re-validate the shape at the service layer so a
            # bad payload coming from a non-SPA caller (CLI,
            # scripts) still hits the same guard.
            v = validate_hours_payload(v)
        if k == "mt_companies":
            # Virtual field — encode the {name, enabled} rows into
            # the two CSV columns. ValueError propagates to the
            # controller's 422 like every other validation here.
            from api.Modules.Transfers.Services import (
                encode_money_order_charges, encode_mt_companies,
                encode_mt_company_settings, encode_mt_money_orders_off,
                store_money_order_charges, store_mt_company_roster,
            )
            # Names already on the roster are grandfathered past the
            # new-name length cap (see encode_mt_companies).
            companies_csv, disabled_csv = encode_mt_companies(
                v, existing=[n for n, _ in store_mt_company_roster(store)],
            )
            # setattr dodges the SQLAlchemy 1.x Column[str] typing
            # trap (same pattern as the loop's setattr below).
            setattr(store, "companies", companies_csv)
            setattr(store, "companies_disabled", disabled_csv)
            setattr(store, "companies_money_orders_off",
                    encode_mt_money_orders_off(v))
            setattr(store, "money_order_charges", encode_money_order_charges(
                v, store_money_order_charges(store),
            ))
            setattr(store, "mt_company_settings",
                    encode_mt_company_settings(v, store))
            continue
        if k == "transfer_countries":
            from api.Modules.Transfers.Services import (
                encode_transfer_countries,
            )
            setattr(store, "transfer_countries",
                    encode_transfer_countries(v))
            continue
        if k == "enforce_business_hours":
            # Coerce truthy values so a CLI / curl POST with "1"
            # or "true" still writes a Boolean column cleanly.
            v = bool(v)
        if k == "timeclock_require_passkey":
            v = bool(v)
        if k == "timeclock_require_geofence":
            v = bool(v)
        if k == "timeclock_late_minutes_threshold":
            v = max(0, min(240, int(v)))
        setattr(store, k, v)
    db.flush()
    return store

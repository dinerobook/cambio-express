"""Tenancy — Models.

The multi-tenant primitives: who owns the system, who works for which
store, how owners link multiple stores together.

* ``Store``             — one row per business that bought DineroBook.
                          Carries plan / billing / addon / trial /
                          retention state.
* ``User``              — every login account, scoped to a store
                          (or NULL for superadmin). Carries 2FA
                          state, notification toggles, profile
                          fields.
* ``StoreEmployee``     — a person at a store, one row each: with a
                          login of the store or of another one, or
                          with none.
* ``StoreMember``       — a further store a person works in, with
                          their role there (their own store stays
                          on ``User.store_id``).
* ``StoreOwnerLink``    — many-to-many between umbrella owners and
                          the stores they oversee.
* ``OwnerConnectCode``  — owner-minted invite code a store admin
                          redeems to connect their store.
"""
from __future__ import annotations

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer,
    String, Text, UniqueConstraint, true,
)
from api.Core.PasswordHash import check_password_hash, generate_password_hash

from sqlalchemy.orm import relationship

from api.Core.Database import Base
from api.Core.Clock import utc_now


# What kind of business a Store is — drives which product modules
# are on by default (see Billing/Services/feature_flags.py bundle
# map). "msb_hybrid" = the original money-service-business profile
# (all money-services modules on); it is ALSO the safe fallback for
# every pre-pivot store, which is why the column defaults to it.
BUSINESS_TYPES = ("cstore", "gas_station", "grocery", "msb_hybrid")

BUSINESS_TYPE_LABELS = {
    "cstore":      "Convenience store",
    "gas_station": "Gas station",
    "grocery":     "Grocery store",
    "msb_hybrid":  "Money services / hybrid",
}


class Store(Base):
    __tablename__ = "tenancy_store"
    id            = Column(Integer, primary_key=True)
    name          = Column(String(120), nullable=False)
    slug          = Column(String(60), unique=True, nullable=False)
    business_type = Column(String(20), default="msb_hybrid", nullable=False)
    email         = Column(String(120), default="")
    phone         = Column(String(40), default="")
    address       = Column(String(255), default="")
    # The rest of the US address (USPS Pub 28; api/Core/Address.py):
    # ``address`` above is line 1. Empty = not given.
    address_line2 = Column(String(255), default="")
    city          = Column(String(60), default="")
    state         = Column(String(2), default="")
    zip_code      = Column(String(10), default="")
    plan          = Column(String(30), default="trial")
    # Billing cadence for paid plans. "" for trial / inactive; "monthly"
    # or "yearly" for basic / pro. Set from the Stripe price_id in the
    # checkout webhook. Lets the superadmin overview split paid counts
    # by cycle and compute a precise MRR.
    billing_cycle = Column(String(10), default="")
    stripe_customer_id     = Column(String(60), default="")
    stripe_subscription_id = Column(String(60), default="")
    # Phase 2 bank-transaction sync rate-limit. Each Transaction.list
    # call costs per-account; we cap manual syncs at MAX_BANK_SYNCS_PER_DAY
    # and require BANK_SYNC_COOLDOWN_MINUTES between them.
    bank_sync_last_at      = Column(DateTime, nullable=True)
    bank_sync_count_today  = Column(Integer, default=0)
    bank_sync_count_date   = Column(Date, nullable=True)
    is_active     = Column(Boolean, default=True)
    created_at    = Column(DateTime, default=utc_now)
    trial_ends_at = Column(DateTime, nullable=True)
    grace_ends_at = Column(DateTime, nullable=True)
    addons        = Column(String(255), default="")
    canceled_at           = Column(DateTime, nullable=True)
    data_retention_until  = Column(DateTime, nullable=True)
    # Superadmin store freeze (PR C). When ``frozen_at`` is set the store
    # is suspended by the platform operator (abuse, dispute, non-payment
    # follow-up) — DISTINCT from trial-expired and from retention-pause.
    # The SPA gates a frozen store's users to a "suspended, contact
    # support" screen. Cleared by the superadmin unfreeze action.
    # ``frozen_reason`` is operator context shown in the audit log + the
    # superadmin UI (not surfaced to the store's users).
    frozen_at             = Column(DateTime, nullable=True)
    frozen_reason         = Column(String(200), default="")
    # Superadmin comp plan. ``comped_at`` set = the store has a paid
    # plan for free; any Stripe subscription is paused meanwhile
    # (``Superadmin.Services.comp``). ``comp_reason`` is operator
    # context for the store page + audit log. A real checkout ends
    # the comp; a Stripe cancellation leaves a comped store alone.
    comped_at             = Column(DateTime, nullable=True)
    comp_reason           = Column(String(200), default="")
    # Trial-reminder dedup. send_trial_reminders() stamps this the
    # first time it sends; cleared on checkout.session.completed so a
    # second trial (post-reactivation) gets its own fresh reminder.
    trial_reminder_sent_at = Column(DateTime, nullable=True)
    # Daily-summary digest dedup. Stamped by the
    # ``send_daily_summaries`` cron after a successful pass — a
    # re-run on the same date is a no-op. Set NEVER cleared (once
    # we've sent for a date, we've sent).
    daily_summary_sent_for = Column(Date, nullable=True)
    # Same idempotency marker for the missed-shift digest cron.
    # Set by ``Notifications/Services/missed_shifts.run`` after a
    # store's digest is processed for a given date.
    missed_shifts_sent_for = Column(Date, nullable=True)
    # Comma-separated list of money-transfer companies this store works
    # with. Empty string falls through to DEFAULT_MT_COMPANIES. Resolve
    # via store_mt_companies(store) — never read this column directly.
    companies     = Column(String(500), default="")
    # CSV subset of `companies` that's toggled OFF in Settings → the
    # company stays on the roster (and in historical data) but is
    # hidden from the daily book + transfer form. Always resolve via
    # store_mt_companies / store_mt_company_roster — never read raw.
    companies_disabled = Column(String(500), default="")
    # CSV subset of the roster that does NOT sell money orders (Settings
    # → Money transfer companies → "Money orders" switch). NULL / empty
    # = every company sells them, so stores that never touched the
    # switch keep the Money orders tab exactly as before. Resolve via
    # store_money_order_companies — never read raw.
    companies_money_orders_off = Column(String(500), nullable=True)
    # JSON {company: dollars} — what each company charges the store per
    # money order (Settings → Money services). The Monthly P&L takes
    # count × charge off the money order fees. NULL = no charges set.
    # Read via Transfers.Services.store_money_order_charges.
    money_order_charges = Column(Text, nullable=True)
    # The store's countries for the transfer form's country picker
    # (Settings → General → Transfer countries), CSV in display order.
    # NULL / empty = the built-in list the form always showed, so a
    # store that never edits it sees no change. Resolve via
    # store_transfer_countries — never read raw.
    transfer_countries = Column(Text, nullable=True)
    # JSON {lower-cased company: {"services_off": [service, ...]}} — the
    # services (transfer, bill_payment, top_up, recharge) a company does
    # NOT handle (Settings → Money services). NULL = every company
    # handles every service, as before the setting existed. Read via
    # Transfers.Services.store_service_companies — never raw.
    mt_company_settings = Column(Text, nullable=True)
    # The bank the store's money services run through (Settings → Money
    # services), a key of BankSync.Services.msb_banks.MSB_BANKS: how many
    # accounts to connect and which built-in bank rules apply. NULL = no
    # bank picked, the built-in rules every store had before. Read via
    # store_msb_bank — never raw.
    msb_bank = Column(String(40), nullable=True)
    # Which connected bank account is the MSB account (a
    # bank_stripe_account id of this store, checked on save; no FK).
    msb_bank_account_id = Column(Integer, nullable=True)
    # JSON list of the picked bank's built-in rules (by their words)
    # this store turned off (Bank & rules). NULL = all on. Read via
    # msb_banks.rules_off — never raw.
    msb_bank_rules_off = Column(Text, nullable=True)
    # The first bank day the picked bank's rules apply to, set when the
    # bank is changed. NULL = every day. Older rows keep their answers.
    msb_bank_since = Column(Date, nullable=True)
    # The fee a new returned check starts with. NULL = none ($0).
    return_check_fee_default = Column(Float, nullable=True)
    # Reconcile: an ACH pull off the daily book by up to this much is
    # accepted in one click onto the P&L's "ACH differences" line.
    # NULL = $5.00 (Batches `ach_auto.small_difference_cents`).
    ach_small_difference_cents = Column(Integer, nullable=True)
    # Federal tax rate (decimal — 0.01 = 1%) applied to every transfer at
    # save time. The transfer form treats Federal Tax as read-only and the
    # server always recomputes from send_amount × this rate, so employees
    # can't tamper with it. Admins override via Settings → Store if their
    # state or vendor has a different rate.
    federal_tax_rate = Column(Float, default=0.01, nullable=False)
    # Sales tax rate (decimal — 0.0825 = 8.25%) applied to a day's
    # Taxable Sales in the daily book. When > 0 the daily-book editor
    # auto-computes Sales Tax = taxable_sales × this rate and shows it
    # read-only, so the operator can't mistype it. 0 (the default)
    # means "no rate configured" — the Sales Tax field stays manually
    # editable, preserving the pre-setting behavior. Admins set this
    # via Settings → Store.
    sales_tax_rate   = Column(Float, default=0.0, nullable=False)
    # Receipt customization. Stamped onto every printed transfer
    # receipt under /app/transfers/{id}/receipt. All three default
    # to "" so an unconfigured store falls back to the plain
    # receipt layout (store name + system footer).
    #   - receipt_logo_url: public URL of the store's logo image
    #     for the receipt header. Empty → use the store name as a
    #     text wordmark.
    #   - receipt_footer:   free-form text printed at the bottom
    #     of every receipt. Refund policy, compliance line,
    #     thank-you. Trimmed to keep the printable area on one
    #     thermal-printer page.
    #   - receipt_tax_id:   federal tax ID / EIN / VAT — printed
    #     near the header when set. Some jurisdictions require it.
    receipt_logo_url = Column(String(500), default="")
    receipt_footer   = Column(String(500), default="")
    receipt_tax_id   = Column(String(40),  default="")
    legal_name       = Column(String(200), default="")
    ein              = Column(String(20),  default="")
    business_address = Column(String(500), default="")
    # IANA timezone (e.g. ``America/Chicago``). Used as a fallback
    # for date / time rendering when the viewing user hasn't set
    # their own ``User.timezone``. Empty string means "unset" —
    # the renderer keeps falling back (to the browser default).
    # Admins set this on /app/settings so daily-book timestamps,
    # audit-log entries, etc. render in store-local time for
    # operators who haven't customized their profile.
    timezone         = Column(String(60), default="")
    # Weekly business-hours schedule. JSON list of exactly 7
    # entries (one per ISO weekday, Mon-Sun) — see
    # ``api/Modules/Admin/Services/store_hours.py`` for the
    # canonical shape + validation. NULL means "not configured"
    # — the settings page hydrates a sane default (Mon-Sat
    # 09:00-18:00 / Sun closed) so the operator can save in one
    # click.
    store_hours      = Column(JSON, nullable=True)
    # The store Admin's boxes the platform changed (owner, 2026-12-10:
    # "admin ka role ... super admin edit kar sake"): {"resource.action":
    # true | false}. NULL / missing = the default, which is every box
    # of the store's modules except ``ADMIN_OFF_BY_DEFAULT``
    # (api/Core/Permissions/admin_modules.py).
    admin_boxes      = Column(JSON, nullable=True)
    # When True, the transfer create / update endpoints refuse
    # saves outside the configured ``store_hours`` window. The
    # soft yellow warning on the New Transfer form fires
    # independently — this toggle is what escalates the warning
    # into a hard 422 gate. Default False so existing stores
    # keep working without opt-in.
    enforce_business_hours = Column(Boolean, default=False)
    # Anti-buddy-punching gate — when True, every clock-in /
    # clock-out demands a fresh WebAuthn assertion from the
    # roster member's registered passkey (Windows Hello,
    # Touch ID, Face ID, hardware key). Default False so
    # existing stores keep working without enrollment; the
    # admin flips it on once every active roster member has
    # registered via /app/admin/timeclock/credentials.
    timeclock_require_passkey = Column(Boolean, default=False)
    # Geofence gate (anti-buddy-punching companion to the
    # passkey toggle). When ``timeclock_require_geofence`` is
    # True, every clock-in / clock-out has to include the
    # cashier's lat/lng and land within ``radius_m`` of the
    # store's pinned location. The passkey gate proves "this
    # is the right person"; the geofence proves "they're
    # physically at the store". Admin pins the location once
    # by tapping "Use current location" at the store terminal.
    timeclock_geofence_lat       = Column(Float, nullable=True)
    timeclock_geofence_lng       = Column(Float, nullable=True)
    timeclock_geofence_radius_m  = Column(Integer, default=100)
    timeclock_require_geofence   = Column(Boolean, default=False)
    # Lateness threshold in store-local minutes: the payroll
    # history page flags an entry as "late" only when the
    # ``entry.clock_in_at`` exceeds the matching shift's
    # ``start_time`` by this many minutes.  Default 5 — small
    # enough to catch real lateness, big enough to absorb the
    # cashier walking from the door to the terminal.
    timeclock_late_minutes_threshold = Column(Integer, default=5)
    # Referral: the ReferralCode this store used when signing up (if any).
    # Set once at signup from ?ref=<code>, never mutated afterwards. We
    # use this on the first paid conversion to apply credits to both
    # sides of the referral. ``use_alter=True`` breaks the
    # Store↔ReferralCode dependency cycle during create_all / drop_all —
    # the table is created without the FK first, then the FK is added
    # via ALTER TABLE.
    referred_by_code_id = Column(Integer,
        ForeignKey("billing_referral_code.id", use_alter=True,
                    name="fk_store_referred_by_code"),
        nullable=True)
    referee_credit_applied_at = Column(DateTime, nullable=True)


class User(Base):
    __tablename__ = "tenancy_user"
    id            = Column(Integer, primary_key=True)
    store_id      = Column(Integer, ForeignKey("tenancy_store.id"), nullable=True)
    username      = Column(String(80), nullable=False)
    password_hash = Column(String(200), nullable=False)
    role          = Column(String(20), default="employee")
    full_name     = Column(String(120), default="")
    created_at    = Column(DateTime, default=utc_now)
    is_active     = Column(Boolean, default=True)
    # TOTP-based 2FA. Mandatory for superadmin (see _needs_totp_enroll /
    # _totp_is_enrolled); other roles ignore these columns today. The
    # secret is base32 and stored plaintext — the DB itself is the
    # trust boundary.
    totp_secret      = Column(String(64), nullable=True)
    totp_enrolled_at = Column(DateTime, nullable=True)
    # Profile fields. email is freeform on save (we coerce-strip-lower);
    # validation lives in _update_user_profile.
    email            = Column(String(255), default="")
    phone            = Column(String(40), default="")
    # The login's own address, optional (owner, 2026-12-06: every form
    # that makes a login asks the same fields; Auth/Services/new_login).
    address          = Column(String(255), default="")
    # The rest of the US address (USPS Pub 28; api/Core/Address.py):
    # ``address`` above is line 1. Empty = not given.
    address_line2 = Column(String(255), default="")
    city          = Column(String(60), default="")
    state         = Column(String(2), default="")
    zip_code      = Column(String(10), default="")
    # Canonical form of `phone`, digits only with the NANP country
    # code dropped — see api/Modules/Auth/Services/identity.py. Sign-in
    # matches on THIS, never on `phone`: `phone` holds the number as
    # the operator typed it ("(555) 123-4567") and a login has to work
    # whatever punctuation the person uses. Maintained on write by
    # `set_login_phone`; indexed because sign-in filters on it alone.
    login_phone      = Column(String(20), default="", index=True)
    timezone         = Column(String(60), default="")
    last_login_at    = Column(DateTime, nullable=True)
    # Platform staff (role "staff", api/Modules/Staff): the staff role
    # that says what this login may do, who made it (a user id: the
    # superadmin or another staff user; deletes and the users list
    # reach only downward from it), and when it was deleted (a staff
    # login is never removed, so the audit log keeps its name).
    # Not a foreign key (a plain ALTER on the busiest table, no batch
    # rebuild); a staff role is never deleted while anyone has it.
    staff_role_id    = Column(Integer, nullable=True, index=True)
    created_by_id    = Column(Integer, nullable=True, index=True)
    deleted_at       = Column(DateTime, nullable=True)
    # UI theme preference. Dark is the design-system default; users
    # who want light explicitly opt in via /account/profile. Stored
    # per-user (not per-device) so the preference follows the user
    # across browsers / devices. Logged-out pages always render dark.
    theme_preference = Column(String(8), default="dark")
    # UI language (Spanish in the app, 2026-11-04). NULL = English,
    # the default, so nobody sees a change until they pick Spanish
    # under Settings → Profile. Read through
    # ``api.Modules.Auth.Services.profile.normalize_language``.
    language = Column(String(8), nullable=True)
    # The old per-user module list (U-3). Unused since 2026-12-09 (owner: the per-person module list only
    # hid menu items while the boxes still allowed the pages; access
    # comes from the boxes alone). Kept: a column is never dropped
    # from a running database without a backfill step.
    module_access = Column(String(300), nullable=True)
    # Named access role (R-3). NULL = no role: the user runs on
    # their own overlay (or pure role defaults). Set means the
    # StoreRole owns this user's overlay and rewrites it whenever
    # the role is edited.
    store_role_id = Column(
        Integer, ForeignKey("tenancy_store_role.id"), nullable=True, index=True,
    )
    # Notification preferences. Opt-out (default True) for the one we
    # ship in v1 — a trial-ending reminder. Adding more toggles is one
    # column per channel here + the matching sender.
    notify_trial_reminders = Column(Boolean, default=True)
    # Announcement broadcast emails are higher-volume (every superadmin
    # announcement fans out to every opted-in user), so opt-in by default.
    notify_announcement_email = Column(Boolean, default=False)
    # Locked-day digest fires when an admin locks the daily book. Goes
    # to owners + admins of the store. Default True (mirrors the
    # trial-reminder opt-out pattern) — close-outs are a high-signal
    # event the owner usually wants to see.
    notify_locked_day_digest = Column(Boolean, default=True)
    # Daily-summary digest fires nightly via the
    # ``send_daily_summaries`` cron — one email per store with the
    # previous day's transfer count + receipts + disbursements +
    # over/short. Goes to admins + linked owners. Opt-out (default
    # True) so close-out numbers reach owners by morning.
    notify_daily_summary = Column(Boolean, default=True)
    # Per-kind push-channel toggles. Default True — once a user
    # enables browser notifications at the channel level (via
    # ``/api/v2/auth/push/subscribe``), every kind is on by
    # default and the user opts out individually. Mirrors the
    # email pattern above so the two channels stay symmetric.
    notify_trial_reminders_push    = Column(Boolean, default=True)
    notify_announcement_push       = Column(Boolean, default=True)
    notify_locked_day_digest_push  = Column(Boolean, default=True)
    notify_daily_summary_push      = Column(Boolean, default=True)
    # Support-ticket updates: staff replied / status changed on a
    # ticket this user created. Applies to every role (anyone can
    # file a ticket). Opt-out (default True) — a support answer is
    # exactly the email people expect to get.
    notify_ticket_updates          = Column(Boolean, default=True)
    notify_ticket_updates_push     = Column(Boolean, default=True)
    # notify_high_variance(_push) and notify_store_offline(_push) were
    # switches for two alerts nothing ever sent; removed 2026-12-11.
    # The four columns stay in tenancy_user until a later revision
    # drops them (BACKLOG), so the release still running during the
    # deploy can read its users.
    # New sign-in alert: someone signed in from a device this account
    # has not used before. Off until the person switches it on; NULL =
    # never chosen = off (``new_sign_in.wants_new_sign_in``).
    notify_new_sign_in             = Column(Boolean, nullable=True)
    notify_new_sign_in_push        = Column(Boolean, nullable=True)
    # Deliverability suppression — stamped when Resend reports a hard
    # bounce on this user's email. ``_send_email()`` skips suppressed
    # recipients.
    email_bounced_at    = Column(DateTime, nullable=True)
    __table_args__ = (
        UniqueConstraint("store_id", "username"),
        # Cross-store username lookup. The unique constraint above
        # leads with `store_id`, so it can't serve queries that
        # filter on `username` alone — `verify_password_cross_store`
        # (the generic `/login` POST), `find_user_by_username`
        # (CLI password reset / superadmin recovery), and the
        # signup duplicate-check (`User.username == email`) all
        # scan the table without this index.
        Index("ix_tenancy_user_username", "username"),
    )

    def set_login_phone(self, raw: str | None) -> None:
        """Set `phone` as typed and `login_phone` to its canonical
        form. Always go through this rather than assigning `phone`
        directly — a raw assignment leaves `login_phone` stale and
        the person silently loses phone sign-in."""
        from api.Modules.Auth.Services.identity import normalize_phone
        setattr(self, "phone", (raw or "").strip())
        setattr(self, "login_phone", normalize_phone(raw))

    def set_password(self, pw: str) -> None:
        # ``password_hash`` is declared via SQLAlchemy 1.x
        # ``Column[str]``; the instrumented attribute accepts a
        # bare string at runtime but mypy reads the class-level
        # declaration. setattr keeps the assignment typed.
        setattr(self, "password_hash", generate_password_hash(pw))

    def check_password(self, pw: str) -> bool:
        # SQLAlchemy 1.x-style ``Column[str]`` reads as ``Column[str]``
        # instead of ``str``, even though the runtime value is a
        # bare string. Cast at the boundary to keep callers typed.
        return check_password_hash(str(self.password_hash), pw)


class StoreEmployee(Base):
    """A person at a store: ONE row each (owner, 2026-12-28: "banda ek
    hi bar banega, admin bhi ek terha ka employee hi ha").

    Payroll basics, personal / contact details and, when the person
    signs in, their login (``user_id``): one of the store's own, or a
    person from another store who works here too (``StoreMember``). So
    one login may have one row at EACH store it works at, never two at
    one. A person can be here with no login (a cashier who only punches
    in and is picked in "Processed by"); a login is never without its
    row: ``Admin/Services/employees.py`` makes it with the login.
    Keeping this data here, not on ``User``, keeps payroll and personal
    fields off the auth row and behind the ``users.*`` boxes.

    Admins deactivate (never delete) entries so historical
    attribution survives.
    """

    __tablename__ = "tenancy_store_employee"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    name       = Column(String(120), nullable=False)
    is_active  = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utc_now)
    # Pay rate in USD/hour for the paystub computation. Default
    # 0.0 means "rate not configured" — the paystub view shows
    # the gross-pay column as a dash and the admin sets the
    # value from the Team settings page. A negative rate doesn't
    # make sense; the admin endpoint enforces ``>= 0``.
    hourly_rate = Column(Float, default=0.0, nullable=False)

    # In payroll or not (owner, 2026-12-28): the switch on the person's
    # Payroll tab. Off, their other payroll boxes are hidden (kept as
    # typed) and nothing new is taken for them: no clock in, no planned
    # shift, no payroll entry. What they have stays. A record made with
    # a login starts off.
    payroll_enabled = Column(
        Boolean, default=True, nullable=False, server_default=true(),
    )

    # ── E-1: the login and the HR/personal fields ──
    # The person's login. Once per store (``__table_args__``);
    # nullable because plenty of employees never sign in. ondelete SET
    # NULL isn't declared: a login is soft-deleted, and the store purge
    # (``Billing/Services/retention.py``) clears it.
    user_id = Column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True, index=True,
    )
    hired_on      = Column(Date, nullable=True)
    date_of_birth = Column(Date, nullable=True)
    email         = Column(String(255), default="", nullable=False)
    phone         = Column(String(40), default="", nullable=False)
    address_line1 = Column(String(255), default="", nullable=False)
    address_line2 = Column(String(255), default="", nullable=False)
    # The rest of the US address (owner, 2026-12-09: the same five
    # parts as the login, api/Core/Address.py; ``address_line1`` is
    # line 1).
    city          = Column(String(60), default="", nullable=False, server_default="")
    state         = Column(String(2), default="", nullable=False, server_default="")
    zip_code      = Column(String(10), default="", nullable=False, server_default="")
    # Display metadata for the payroll section (weekly / biweekly /
    # semimonthly / monthly). Empty = not configured; validation
    # lives in the Admin service, not the column.
    payroll_schedule = Column(String(20), default="", nullable=False)
    __table_args__ = (
        Index(
            "uq_tenancy_store_employee_store_user", "store_id", "user_id",
            unique=True,
        ),
    )


class StoreOwnerLink(Base):
    __tablename__ = "tenancy_store_owner_link"
    id        = Column(Integer, primary_key=True)
    owner_id  = Column(Integer, ForeignKey("tenancy_user.id"), nullable=False)
    store_id  = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    linked_at = Column(DateTime, default=utc_now)
    # Who linked it from the superadmin's Stores page (NULL = the
    # owner's own invite code, or the superadmin before this was
    # recorded). Staff unlink only links they or their staff made.
    created_by = Column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("owner_id", "store_id"),)


class StoreMember(Base):
    """A store a person works in BESIDES their own (owner,
    2026-12-04: "store A mein jo user kaam karta hai woh store B
    mein bhi kar sakta hai").

    One person keeps one login. Their own store stays where it was,
    on ``User.store_id`` with ``User.role`` — nothing about a
    one-store login changed. Each further store is one row here
    with the role the person has THERE, so the same person can be an
    admin at one store and an employee at another. The sign-in moves
    between them with ``/auth/switch-store``; the live principal
    checks this row on every request, so removing it or changing its
    role ends that store's session at once.

    A row is made when the person accepts the store's invite
    (``StoreInvite``). ``role`` is ``admin`` or ``employee``; an
    employee's ``store_role_id`` is the store's saved role they hold
    there, whose boxes are written as their overlay in that store's
    domain (an Admin follows the store's modules and has none).
    Rules and checks: ``Auth/Services/members.py``.
    """

    __tablename__ = "tenancy_store_member"
    id       = Column(Integer, primary_key=True)
    user_id  = Column(
        Integer, ForeignKey("tenancy_user.id"), nullable=False, index=True,
    )
    store_id = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    role     = Column(String(20), nullable=False, default="employee")
    store_role_id = Column(
        Integer, ForeignKey("tenancy_store_role.id"), nullable=True,
    )
    # Who added the row (a user id; provenance only, not a FK).
    added_by   = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint(
            "user_id", "store_id", name="uq_tenancy_store_member_user_store",
        ),
    )


class StoreInvite(Base):
    """A store's invite to one email address, with the role the
    person will hold there (owner, 2026-12-04: "invite email se hi
    honga"; "agar already existing user ha toh bell AUR link dono
    jaye").

    Every invite email carries the sign-up link (``/join?token=…``):
    an email with no login makes its login there, which lands in this
    store with the role; a login signs in and accepts there (the
    token proves the mailbox). The login the email belonged to when
    the invite was made (``invited_user_id``) also sees it in the bell
    and accepts on ``/invites``. Accepting makes a ``StoreMember``
    row.

    The link's token is stored only as its sha256 (``token_hash``),
    like a password reset. An invite is single use and lasts
    ``Auth/Services/invites.INVITE_DAYS``. Exactly one of
    ``accepted_at`` / ``declined_at`` / ``cancelled_at`` ends it; a
    new invite to the same email at the same store cancels the old
    one. ``email`` is stored lower-cased. ``role`` is ``admin`` or
    ``employee``; an employee invite names the saved role
    (``store_role_id``). Rules: ``Auth/Services/invites.py``.
    """

    __tablename__ = "tenancy_store_invite"
    id = Column(Integer, primary_key=True)
    store_id = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    email = Column(String(255), nullable=False, index=True)
    role = Column(String(20), nullable=False, default="employee")
    store_role_id = Column(
        Integer, ForeignKey("tenancy_store_role.id"), nullable=True,
    )
    token_hash = Column(String(64), nullable=False)
    # Who sent it (a user id; provenance only, not a FK).
    invited_by = Column(Integer, nullable=True)
    # The one login this email belonged to when the invite was made
    # (a user id, not a FK). Only that login sees the invite in its
    # bell and accepts it without the link: an email on a login is
    # not verified, so a login that types someone else's address
    # later must not pick their invite up. NULL (no login, or more
    # than one with the address): only the link's token accepts.
    invited_user_id = Column(Integer, nullable=True)
    # The employee record this invite was made for (owner, 2026-12-09:
    # one person, one record): Add employee with "Can sign in" makes
    # the record and the invite together, and the login the link
    # makes is linked to it (``StoreEmployee.user_id``). NULL for an
    # invite that names nobody yet.
    store_employee_id = Column(Integer, nullable=True, index=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    accepted_at = Column(DateTime, nullable=True)
    # The login that accepted (a user id, not a FK: the row outlives
    # nothing it points at, the purge clears it with the store).
    accepted_by = Column(Integer, nullable=True)
    declined_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    __table_args__ = (
        UniqueConstraint(
            "token_hash", name="uq_tenancy_store_invite_token_hash",
        ),
    )


class OwnerConnectCode(Base):
    """Owner-generated invite code that a store admin redeems to link
    their store to the owner's umbrella.

    Flow:
        1. Owner signs up (free; can have zero linked stores).
        2. Owner mints a code from /owner/connect — 8 chars, 7-day TTL.
        3. Owner gives the code to a store admin out of band (phone, email).
        4. Store admin enters the code on /admin/settings → Owner tab.
        5. Server creates a StoreOwnerLink, marks the code used.

    Disconnect is owner-side only: /owner/unlink/<store_id>. The store
    admin sees a read-only "Connected to <Owner Name>" message and a
    note to contact the owner if they need to disconnect.
    """

    __tablename__ = "tenancy_owner_connect_code"
    id               = Column(Integer, primary_key=True)
    owner_id         = Column(Integer, ForeignKey("tenancy_user.id"), nullable=False)
    code             = Column(String(8), unique=True, nullable=False)
    created_at       = Column(DateTime, default=utc_now)
    expires_at       = Column(DateTime, nullable=False)
    used_at          = Column(DateTime, nullable=True)
    used_by_user_id  = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    used_by_store_id = Column(Integer, ForeignKey("tenancy_store.id"), nullable=True)
    revoked_at       = Column(DateTime, nullable=True)


class StoreRole(Base):
    """A named, reusable access matrix — R-3, "save this matrix as
    a role".

    R-1 gave every user a permission overlay; R-2 gave the user
    form a matrix editor seeded from hardcoded presets. Both stop
    at ONE user: two people meant to have identical access were
    ticked out by hand and then drifted, with nothing to say they
    had.

    A role fixes that by OWNING its members' overlays. It is not a
    new layer in the permission resolution path — assigning or
    editing a role writes through ``set_user_permissions`` into
    the same per-user Casbin overlay that already existed, so
    ``check_permission`` and JWT baking are untouched. That was
    deliberate: the resolution order is a documented security
    contract (Auth INVARIANTS.md) and this feature has no business
    changing it.

    **Propagation is LIVE** (owner's call): editing a role rewrites
    every member's overlay and revokes their sessions. A role whose
    edits didn't propagate would just be a preset with extra steps,
    and presets already exist.

    **Editing one member's access individually DETACHES them** from
    the role, keeping their custom matrix. The alternative — leave
    them attached — plants a time bomb: someone tweaks Amber's
    access, sees it save, and the next role edit silently reverts
    it. Detaching makes the divergence visible; the roster shows
    "Custom access" instead of the role's name.
    """

    __tablename__ = "tenancy_store_role"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    name       = Column(String(60), nullable=False)
    # Provenance only, and deliberately NOT a foreign key: user
    # already points at store_role, so an FK back to user would
    # close a cycle that SQLite cannot order for DDL (it has no
    # ALTER to defer with). The value is who created the role, not
    # a relationship anything traverses.
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now)
    __table_args__ = (UniqueConstraint("store_id", "name"),)

    permissions = relationship(
        "StoreRolePermission", back_populates="role",
        cascade="all, delete-orphan",
    )


class StoreRolePermission(Base):
    """One granted (resource, action) pair on a role.

    Only GRANTS are stored. A resource with no rows is denied, not
    "inherit" — the role is the complete answer for a member, the
    same explicit-write contract ``set_user_permissions`` applies
    to a hand-ticked matrix. Storing denials too would let the two
    representations disagree.
    """

    __tablename__ = "tenancy_store_role_permission"
    id       = Column(Integer, primary_key=True)
    # Denormalized so the retention purge can sweep by store like
    # every other per-store table (same reason DepartmentSale
    # carries one).
    store_id = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    role_id  = Column(
        Integer, ForeignKey("tenancy_store_role.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    resource = Column(String(40), nullable=False)
    action   = Column(String(20), nullable=False)
    __table_args__ = (
        UniqueConstraint("role_id", "resource", "action"),
    )

    role = relationship("StoreRole", back_populates="permissions")


__all__ = [
    "OwnerConnectCode", "Store", "StoreEmployee", "StoreMember",
    "StoreOwnerLink",
    "StoreRole", "StoreRolePermission", "User",
]

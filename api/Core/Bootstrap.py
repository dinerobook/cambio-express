"""Bootstrap helpers — schema, indexes, legacy backfills, seed data.

Lifted out of ``app.py``'s ``init_db()`` orchestrator so the new
ASGI entry point (and the standalone scripts) can call them
directly with a SQLAlchemy session / engine, no Flask app_context
required.

Public surface (all idempotent — safe on every boot):

  - :func:`apply_schema(engine, logger=None)` — Alembic
    ``upgrade head``, with the case-2 stamp for pre-managed DBs.
  - :func:`ensure_added_indexes(engine, logger=None)` — the
    ``CREATE INDEX IF NOT EXISTS`` safety-net list for indexes
    Alembic autogenerate doesn't reliably pick up.
  - :func:`drop_legacy_tables(engine, logger=None)` — DROP TABLE
    IF EXISTS for tables retired from the model registry but
    still present in older deploys.
  - :func:`migrate_legacy_line_item_tables(session)` — one-shot
    copy of ``DailyDrop`` + ``CheckDeposit`` rows into
    ``DailyLineItem(kind=…)``.
  - :func:`rename_maxi_transfer_to_maxi(session)` — one-shot
    company-name backfill.
  - :func:`seed_feature_flags(session)` — insert the
    ``FeatureFlag`` rows for any keys not already present.

The data tables (``ADDED_INDEXES``, ``DROPPED_TABLES``,
``DEFAULT_FEATURE_FLAGS``) live alongside the functions so tests
can introspect them directly.
"""
from __future__ import annotations

import logging
import os
from typing import Sequence

from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from api.Core.Clock import utc_now


_log = logging.getLogger(__name__)


# Each entry is (index_name, table, column_csv). When adding a new
# index, ALSO declare it on the SQLAlchemy model so a fresh Alembic
# baseline picks it up; this list is the bridge for already-deployed
# DBs.
ADDED_INDEXES: list[tuple[str, str, str]] = [
    # Transfer hot path.
    ("ix_msb_transfer_store_send_date", "msb_transfer", "store_id, send_date"),
    ("ix_msb_transfer_customer_id",     "msb_transfer", "customer_id"),
    ("ix_msb_transfer_created_by",      "msb_transfer", "created_by"),
    ("ix_msb_transfer_status",          "msb_transfer", "status"),
    ("ix_msb_transfer_confirm_number",  "msb_transfer", "confirm_number"),
    # Customer umbrella-upsert lookup. Non-unique on
    # (phone_country, phone_number); the existing unique constraint
    # on (store_id, phone_country, phone_number) stays put.
    ("ix_msb_customer_phone",           "msb_customer", "phone_country, phone_number"),
    # User cross-store username lookup. ``user`` is a Postgres
    # reserved word, but the DDL below double-quotes the table name.
    ("ix_tenancy_user_username",            "tenancy_user",     "username"),
    # LoginEvent DAU/MAU covering composite.
    ("ix_auth_login_event_at_user",      "auth_login_event", "at, user_id"),
    # Missing FK indexes on ``store_id`` for cascade-delete + JOIN
    # performance. Postgres does not auto-index FKs; without these,
    # each cascade in the data-retention purge is a full table scan.
    ("ix_tenancy_store_employee_store_id",      "tenancy_store_employee",      "store_id"),
    ("ix_audit_operator_log_store_id",  "audit_operator_log",  "store_id"),
    ("ix_audit_transfer_store_id",      "audit_transfer",      "store_id"),
    ("ix_msb_daily_drop_store_id",          "msb_daily_drop",          "store_id"),
    ("ix_msb_check_deposit_store_id",       "msb_check_deposit",       "store_id"),
    ("ix_msb_return_check_store_id",        "msb_return_check",        "store_id"),
    ("ix_msb_daily_line_item_store_id",     "msb_daily_line_item",     "store_id"),
    ("ix_bank_stripe_account_store_id", "bank_stripe_account", "store_id"),
    ("ix_tenancy_store_owner_link_store_id",    "tenancy_store_owner_link",    "store_id"),
]


# Legacy tables removed from the model registry but possibly
# present in older deployed DBs. DROP TABLE IF EXISTS is
# idempotent — safe to leave forever.
DROPPED_TABLES: list[str] = ["simplefin_config", "owner_invite_code"]


# Feature flags seeded on first boot.
# Each entry is (key, label, description, enabled_by_default).
DEFAULT_FEATURE_FLAGS: list[tuple[str, str, str, bool]] = [
    ("addon_tv_display", "Add-on: TV Display & Rates",
     "Show the TV Display add-on in the subscription page.", True),
    ("bank_sync", "Bank sync (Stripe)",
     "Enable the Pro-tier Stripe Financial Connections bank sync for stores.",
     True),
    # Off until a store is switched on (owner, 2026-10-21): the
    # owner's store first, every store once it has proven itself.
    # BankSync INVARIANTS.md "Matching".
    ("bank_matching", "Bank matched to daily book",
     "Recognise a bank transaction that is already in the daily book, "
     "link it instead of adding it twice, and let admins dismiss "
     "transactions that were already handled.", False),
    # Off until a store is switched on (owner, 2026-11-04): the
    # top-bar bell, owner's store first. Resolved with
    # ``opt_in_flag_enabled`` — never fails open.
    # api/Modules/Notifications/CLAUDE.md.
    ("notification_bell", "Notification bell",
     "Show the bell in the top bar with the store's to-do items "
     "(days not locked, cash due back, bank rows to check, old "
     "returned checks).", False),
    # Off until a store is switched on (owner, 2026-11-27): the
    # Monthly P&L's Transactions tab, every dollar of the month in
    # one list, categorized in place, counted on the day the daily
    # book has it. Needs ``bank_matching`` on too. Resolved with
    # ``opt_in_flag_enabled`` — never fails open.
    # api/Modules/Monthly/INVARIANTS.md "Transactions".
    ("pl_transactions", "Monthly P&L: transactions",
     "The Transactions tab on the Monthly P&L: every bank row and "
     "daily book entry of the month in one list, categorized in "
     "place, with a rule from any row. Bank rows count in the month "
     "the daily book has them. Needs Bank matched to daily book.",
     False),
    # Off until a store is switched on (owner, 2026-12-14): each money
    # transfer company's ACH calendar, set up once, and its pulls
    # found in the bank feed and reconciled with the daily book's
    # figures. Reads the daily book, never writes it. Resolved with
    # ``opt_in_flag_enabled`` — never fails open.
    # api/Modules/Batches/CLAUDE.md "ACH auto-reconcile".
    ("ach_auto_reconcile", "ACH batches: auto-reconcile",
     "Set each money transfer company's ACH days once; DineroBook "
     "works out each pull from the daily book, finds it in the bank "
     "and marks the ACH batch and the bank row reconciled. Reads the "
     "daily book, never changes it. Needs Bank sync.", False),
    # Off until a store is switched on (owner, 2026-12-16): one
    # reconcile engine for the bank feed. Every sync, "Match now" and
    # "Check now" run the same fixed order (ACH pulls, bank rules,
    # daily book match) and the bell counts each thing to do once.
    # Resolved with ``opt_in_flag_enabled`` — never fails open.
    # api/Modules/BankSync/INVARIANTS.md "One engine".
    ("reconcile_one_place", "Reconcile in one place",
     "Every bank check runs one order: money transfer ACH pulls "
     "first, then bank rules, then the daily book match, so a rule "
     "never books an ACH pull onto the daily book and every bank row "
     "gets one answer. The bell counts each row to review once.",
     False),
    # Off until a store is switched on (owner, 2026-11-09): the new
    # standalone check cashing module (customers, companies, fees),
    # owner's store first while it is built. Resolved with
    # ``opt_in_flag_enabled`` — never fails open. Not the same as
    # ``module_check_cashing`` below (Returned checks + fee boxes).
    # api/Modules/CheckCashing/INVARIANTS.md.
    ("check_desk", "Check cashing desk app",
     "The separate Check cashing app behind the top-bar switch: Cash a "
     "check, check customers with their IDs, companies, fees and "
     "settings, on one activated computer. Does not touch the daily "
     "book or any other page.", False),
    # Off until a store is switched on (owner, 2026-11-22): the
    # store daily book takes the register's day close (taxable,
    # lottery, fuel, cards, payouts) and shows the register's figure
    # under each line. One store first, to check it against the
    # store's current back office. Resolved with
    # ``opt_in_flag_enabled`` — never fails open.
    # api/Modules/StoreBook/Services/register_day.py.
    ("register_day_book", "Daily book: register day close",
     "Fill the Retail daily book from the register's day close and "
     "show the register's figure under each line. Needs the store's "
     "departments set up with their types (Account → Departments).",
     False),
    # Off until a store is switched on (owner, 2026-11-28): the Fuel
    # page — gallons sold by grade from the register's fuel report,
    # deliveries and the closing stick typed, the book inventory and
    # the day's over / short in gallons. Resolved with
    # ``opt_in_flag_enabled`` — never fails open.
    # api/Modules/Fuel/CLAUDE.md.
    ("fuel_book", "Fuel book",
     "The Retail Fuel page: each grade's gallons sold from the "
     "register, deliveries and the closing stick typed, the book "
     "inventory and the day's over / short in gallons.", False),
    # Off until a store is switched on (owner, 2026-12-09: "on off ka
    # switch"): the printable transfer receipt. On for a store, each
    # transfer's page gets "Print receipt" and Settings → General the
    # receipt's logo, footer and tax ID. Resolved with
    # ``opt_in_flag_enabled`` — never fails open; the receipt route
    # answers 403 while it is off.
    ("transfer_receipt", "Transfer receipt",
     "A Print receipt button on each money transfer: a paper receipt "
     "for the customer with the store's name, the transfer, the fee, "
     "the tax and what they paid. Its logo, footer and tax ID are set "
     "in Settings → General.", False),
    # Every email a store gets has its own switch (owner, 2026-12-11:
    # "module ki terha card mein dal k switch laga do k chahiye k
    # nahi"). On by default, so nothing changes until the superadmin
    # turns one off for a store (Modules tab, Emails). Resolved with
    # ``store_feature_enabled``; the sender asks it through
    # ``store_email_allowed`` (Notifications/Services/recipients.py).
    # A person's own switches (Account → Notifications) still apply
    # on top. Password reset, invites and the new sign-in alert are an
    # account's own mail and have no store switch.
    ("email_daily_summary", "Email: daily summary",
     "Each morning, yesterday's money transfers, receipts, "
     "disbursements and over / short from the MSB daily book.", True),
    ("email_locked_day_digest", "Email: locked day",
     "When a day of the MSB daily book is locked: its receipts, "
     "disbursements and over / short.", True),
    ("email_missed_shifts", "Email: missed shifts",
     "Each morning, the planned shifts nobody clocked in for.", True),
    ("email_trial_reminders", "Email: trial ending",
     "A reminder in the last 3 days of the trial to subscribe.", True),
    ("email_ticket_updates", "Email: support replies",
     "When support replies to one of the store's tickets or changes "
     "its status.", True),
    ("email_announcements", "Email: platform announcements",
     "Announcements the platform sends by email to the store's "
     "people.", True),
    # Module flags. The business-type bundle decides these per
    # store (``_BUSINESS_TYPE_MODULE_DEFAULTS``); the rows exist so
    # the superadmin store page can set a PER-STORE override
    # — ``PUT /feature-flags/{key}/stores/{id}`` 404s on a key with
    # no row, which left a c-store with no way to turn money
    # services back on. ``enabled_by_default`` only reaches a store
    # whose business type the bundle doesn't know (fail-open, as
    # before these rows existed).
    ("module_money_services", "Module: Money services",
     "Money-transfer ledger, ACH batches and the sender directory. "
     "The business-type bundle turns this OFF for retail types; "
     "add a per-store override to turn it on for one store.", True),
    ("module_lottery", "Module: Lottery",
     "Games, packs and day-close counts.", True),
    ("module_day_close", "Module: Daily book",
     "The Retail daily book: register / shift close totals and "
     "department sales.", True),
    ("module_check_cashing", "Module: Returned checks and check fees",
     "Returned checks pages and the check cashing entries in the "
     "daily book. The desk app is the \"Check cashing desk app\" "
     "switch.", True),
    ("module_price_book", "Module: Price book",
     "Item catalog, vendors and purchase invoices.", True),
]


def _resolve_logger(logger: logging.Logger | None) -> logging.Logger:
    return logger or _log


def apply_schema(engine: Engine, logger: logging.Logger | None = None) -> None:
    """Bring the DB schema up to the latest Alembic revision.

    Three cases:

      1. **Empty DB** (no ``alembic_version``, no app tables) —
         fresh install. ``upgrade head`` runs every revision from
         the baseline.
      2. **Pre-Alembic DB** (no ``alembic_version`` BUT app tables
         already exist) — the production prod database before
         chunk 1 + a few dev DBs that were created via the old
         ``db.create_all()`` path. Running ``upgrade head`` here
         would crash on ``CREATE TABLE`` for tables that already
         exist. Recovery: ``alembic stamp head`` — record "we're
         at head" without running any DDL.
      3. **Managed DB** (``alembic_version`` exists) — normal
         path. ``upgrade head`` applies any new revisions since
         the last boot. No-op when already at head.

    The caller's existing engine is reused via ``cfg.attributes``
    so both Alembic and SQLAlchemy run against the SAME database
    — matters for in-memory SQLite tests where each engine
    creates its own private DB.
    """
    log = _resolve_logger(logger)
    from alembic import command
    from alembic.config import Config

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", str(engine.url))

    prev_skip = os.environ.get("DINEROBOOK_SKIP_INIT_DB")
    try:
        # ``engine.begin()`` opens a transaction and commits on
        # exit (vs ``engine.connect()`` which silently rolls back).
        # The explicit commit is critical for SQLite in-memory
        # tests + StaticPool — without it the upgrade DDL
        # evaporates when the connection returns to the pool.
        with engine.begin() as connection:
            # Serialize migrations across gunicorn workers. With
            # --workers 2+, every worker runs init_db() on boot;
            # without a lock, two workers can race on `upgrade head`
            # and one crashes with "expected to match one row …
            # 0 found" because the alembic_version row is being
            # mutated concurrently. pg_advisory_xact_lock blocks
            # until the first worker's transaction commits, then the
            # second worker's upgrade is a no-op ("already at head").
            if engine.dialect.name == "postgresql":
                from sqlalchemy import text
                connection.execute(text(
                    "SELECT pg_advisory_xact_lock(8675309)"
                ))

            cfg.attributes["connection"] = connection
            inspector = inspect(connection)
            table_names = set(inspector.get_table_names())
            has_alembic_table = "alembic_version" in table_names
            has_app_tables = bool(table_names - {"alembic_version"})
            if not has_alembic_table and has_app_tables:
                # Case 2: schema exists from the pre-Alembic boot
                # path. Stamp head without running any DDL.
                command.stamp(cfg, "head")
                log.info(
                    "Alembic stamped 'head' on pre-managed DB "
                    "(%d existing tables)", len(table_names),
                )
            else:
                # Case 1 (fresh DB) and case 3 (already managed)
                # both take the standard upgrade path.
                command.upgrade(cfg, "head")
                log.info("Alembic upgrade head: OK")
    finally:
        if prev_skip is None:
            os.environ.pop("DINEROBOOK_SKIP_INIT_DB", None)
        else:
            os.environ["DINEROBOOK_SKIP_INIT_DB"] = prev_skip


def ensure_added_indexes(
    engine: Engine,
    logger: logging.Logger | None = None,
    indexes: Sequence[tuple[str, str, str]] = ADDED_INDEXES,
) -> None:
    """Apply the ``ADDED_INDEXES`` safety-net.

    Both sqlite and Postgres support ``CREATE INDEX IF NOT EXISTS``,
    so the same DDL works for both. Each statement runs in its own
    transaction on Postgres so one failure doesn't poison the rest.
    Failures log a warning instead of crashing boot — a missing
    index slows queries but doesn't stop the app.
    """
    log = _resolve_logger(logger)
    try:
        dialect = engine.dialect.name
    except Exception as e:
        log.warning("index migration skipped (no engine): %s", e)
        return
    for name, table, cols in indexes:
        ddl = f'CREATE INDEX IF NOT EXISTS {name} ON "{table}" ({cols})'
        try:
            if dialect == "sqlite":
                with engine.connect() as conn:
                    conn.exec_driver_sql(ddl)
                    conn.commit()
            else:
                with engine.begin() as conn:
                    conn.exec_driver_sql(ddl)
        except Exception as e:
            log.warning("%s CREATE INDEX failed for %s: %s", dialect, name, e)


def drop_legacy_tables(
    engine: Engine,
    logger: logging.Logger | None = None,
    tables: Sequence[str] = DROPPED_TABLES,
) -> None:
    """``DROP TABLE IF EXISTS`` for tables retired from the model
    registry but possibly still present in older deployed DBs."""
    log = _resolve_logger(logger)
    try:
        for table in tables:
            with engine.begin() as conn:
                conn.exec_driver_sql(f'DROP TABLE IF EXISTS "{table}"')
    except Exception as e:
        log.warning("legacy table drop skipped: %s", e)


def seed_feature_flags(session: Session) -> None:
    """Insert the ``FeatureFlag`` rows for any keys not already
    present. Idempotent — re-running only inserts entries with
    new keys, so a default changed in the database is kept across
    deploys."""
    from api.Modules.Billing.Models import FeatureFlag

    for key, label, description, enabled in DEFAULT_FEATURE_FLAGS:
        if not session.query(FeatureFlag).filter_by(key=key).first():
            session.add(FeatureFlag(
                key=key, label=label, description=description,
                enabled_by_default=enabled,
            ))
    session.commit()


def rename_maxi_transfer_to_maxi(
    session: Session,
    logger: logging.Logger | None = None,
) -> None:
    """One-time idempotent backfill: rename legacy 'Maxi Transfer'
    to 'Maxi' in every place a company name is persisted. Safe on
    every boot — after the first run, nothing matches and the
    update is a no-op."""
    log = _resolve_logger(logger)
    from api.Modules.Batches.Models import ACHBatch
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Models import Transfer

    try:
        session.query(Transfer).filter_by(company="Maxi Transfer").update(
            {"company": "Maxi"}
        )
        session.query(ACHBatch).filter_by(company="Maxi Transfer").update(
            {"company": "Maxi"}
        )
        session.query(MoneyTransferSummary).filter_by(
            company="Maxi Transfer",
        ).update({"company": "Maxi"})
        # ``Store.companies`` is a comma-separated string — split,
        # replace, rejoin.
        for s in session.query(Store).filter(
            Store.companies.like("%Maxi Transfer%"),
        ).all():
            parts = [p.strip() for p in (s.companies or "").split(",") if p.strip()]
            setattr(s, "companies", ",".join(
                ["Maxi" if p == "Maxi Transfer" else p for p in parts],
            ))
        session.commit()
    except Exception as e:
        session.rollback()
        log.warning("Maxi Transfer rename backfill skipped: %s", e)


def migrate_legacy_line_item_tables(session: Session) -> int:
    """One-time, idempotent migration: copy legacy ``DailyDrop`` and
    ``CheckDeposit`` rows into ``DailyLineItem(kind='drop' |
    'check_deposit')``.

    Idempotency: for each legacy row, we look for a matching
    ``DailyLineItem`` (same store_id + report_date + kind +
    at_time + amount). If one exists we skip — a re-run inserts
    nothing new. The legacy tables themselves are NOT dropped;
    their rows stay intact as a safety net.

    Returns the number of rows inserted.
    """
    from api.Modules.DailyBook.Models import (
        CheckDeposit, DailyDrop, DailyLineItem,
    )

    inserted = 0
    try:
        legacy_drops = session.query(DailyDrop).all()
    except Exception:
        # Defensive — legacy tables may be already dropped from a
        # freshly-baselined DB.
        legacy_drops = []
    for dd in legacy_drops:
        existing = session.query(DailyLineItem).filter_by(
            store_id=dd.store_id, report_date=dd.report_date,
            kind="drop", at_time=dd.drop_time,
        ).filter(DailyLineItem.amount_cents == dd.amount_cents).first()
        if existing is None:
            session.add(DailyLineItem(
                store_id=dd.store_id, report_date=dd.report_date,
                kind="drop", at_time=dd.drop_time,
                amount=dd.amount, note=dd.note or "",
                created_by=dd.created_by,
                created_at=dd.created_at or utc_now(),
            ))
            inserted += 1
    try:
        legacy_checks = session.query(CheckDeposit).all()
    except Exception:
        legacy_checks = []
    for cd in legacy_checks:
        existing = session.query(DailyLineItem).filter_by(
            store_id=cd.store_id, report_date=cd.report_date,
            kind="check_deposit", at_time=cd.deposit_time,
        ).filter(DailyLineItem.amount_cents == cd.amount_cents).first()
        if existing is None:
            session.add(DailyLineItem(
                store_id=cd.store_id, report_date=cd.report_date,
                kind="check_deposit", at_time=cd.deposit_time,
                amount=cd.amount, note=cd.note or "",
                created_by=cd.created_by,
                created_at=cd.created_at or utc_now(),
            ))
            inserted += 1
    if inserted:
        session.commit()
    return inserted


__all__ = [
    "ADDED_INDEXES",
    "DEFAULT_FEATURE_FLAGS",
    "DROPPED_TABLES",
    "apply_schema",
    "drop_legacy_tables",
    "ensure_added_indexes",
    "migrate_legacy_line_item_tables",
    "rename_maxi_transfer_to_maxi",
    "seed_feature_flags",
]

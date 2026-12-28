"""Data-retention purge.

`purge_expired_stores(db)` hard-deletes any store whose
`data_retention_until` has elapsed. Per CLAUDE.md invariant #4:
on `customer.subscription.deleted` the cancellation Service sets
`data_retention_until = now + 180 days`; this CLI walks every
store past that window and cascades deletes through every
per-store table.

Order matters because the production DB is Postgres with FK
constraints (SQLite in dev / tests is permissive but we keep
the order so behavior is identical between environments).

The walk has three sections:
  1. User-scoped auth rows (Passkey wipe, EmailEvent.user_id null)
     — has to happen before the User rows themselves so the FK
     doesn't orphan on Postgres.
  2. TV Display chain — 4-level FK chain (display → country →
     bank → rate, plus pairings) only the top of which is
     store-keyed; walked explicitly because FK cascade isn't
     declared on the parent.
  3. The generic `_STORE_OWNED_MODELS` registry — every other
     per-store model with a single `store_id` (or override) FK.

Adding a new per-store model means appending to that registry
plus the FK-override map if the column isn't literally
`store_id`.
"""
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session
from api.Core.Clock import utc_now


# Per-store models, in purge order. Kept as a list of class-name
# strings (not class references) so this module can be imported
# without forcing every domain Models package to load — useful for
# test introspection, schema audits, and back-compat with the
# legacy ``app._STORE_OWNED_MODELS`` re-export. The actual purge
# walk uses ``_store_owned_models()`` below which resolves these
# names to class refs.
#
# Order matters: a class must purge before any class that FKs to
# it. Add new per-store models here when introducing them.
STORE_OWNED_MODELS: list[str] = [
    # Bank ↔ daily book matches FK bank_transaction — purge first.
    "BankDailyMatch",
    # Daily balances FK the bank account — before it.
    "BankDailyBalance",
    "TransferAudit", "OperatorAuditLog",
    "Transfer", "ACHPull", "ACHSchedule", "ACHBatch", "DailyReport", "DailyDrop", "CheckDeposit",
    "DailyLineItem", "MoneyTransferSummary", "MoneyServiceSummary",
    # Returned checks FK their batch — checks first.
    "ReturnCheck", "ReturnCheckBatch",
    "CheckPicture", "BadCheckPayment", "BadCheck", "CtrReport", "CashedCheck", "CheckDevice", "CheckCustomerId", "CheckCustomer", "CheckCompany", "CheckCashingSettings",
    "MonthlyFinancial", "MonthlyLineLabel", "MonthlyPLCategory",
    "MonthlyOwnFigure", "MonthClose", "ProfitOwner", "BankRule", "BankTransaction",
    "StripeBankAccount", "StoreOwnerLink",
    # Lottery: counts FK packs FK games — purge in that order.
    "LotteryDaySheet", "LotteryDayCount", "LotteryPack", "LotteryGame",
    # Day close: sale lines FK closes + departments — lines first;
    # the POS merchandise mapping FKs departments too.
    # Catalog: invoice lines and an item's costs FK invoices + items;
    # invoices FK vendors; items FK departments + vendors — purge in
    # that order.
    "DepartmentSale", "HourlySale", "RegisterClose", "PosMerchandiseMap",
    "ItemCost", "ItemCount", "PurchaseInvoiceLine", "PurchaseInvoice",
    # The chart of accounts FKs departments: before Department.
    # An item's price history FKs it; it FKs its category and group.
    "PriceBookItemChange", "PriceBookItem", "ItemCategory", "PriceGroup",
    "Vendor", "StoreBookAccount", "DepartmentCommission",
    "Department",
    # POS import: agent keys + staged journal files (store-scoped).
    # Store Daily Book: originals FK the entry — children first.
    # Store's own lines: values FK the entry and the line — first.
    "StoreDailyEntryOriginal", "StoreDailyLineValue", "StoreDailyEntry",
    "StoreBookLine", "StorePaymentType", "StoreRegisterBookStart",
    "DepartmentPastLine",
    # Retail P&L: typed money, a store's choices on bank categories.
    "RetailPLEntry", "RetailPLBankLine", "RetailPLFigure",
    # Fuel book: day lines FK the day and the grade, blend parts FK
    # grades — children first.
    "FuelPaymentItem", "FuelPayment", "FuelCardFee",
    "FuelInvoiceLine", "FuelInvoice",
    "FuelDayLine", "FuelDay", "FuelBlendPart", "FuelGrade",
    # POS transactions: lines + tenders FK the transaction — purge
    # children first.
    "PosTransactionLine", "PosTransactionTender", "PosTransaction",
    # A connect code names the key it became: purge it first.
    "PosAgentPairing",
    # A staged file's events FK the file: purge them first.
    "PosAgentCredential", "PosItemDaySale", "PosJournalEvent",
    "PosJournalFile", "PosBoInBoxFile",
    # Cashier names the store typed (no FKs).
    "PosCashier",
    # POS movement reports (G-7): no FKs between them.
    "PosFuelGradeMovement", "PosItemSalesMovement",
    "PosMerchandiseCodeMovement", "PosMiscSummaryMovement",
    "PosTaxLevelMovement",
    # TimeClockEntry + TimeClockShift + StoreEmployeePasskey must
    # purge before StoreEmployee (all FK to it).
    "TimeClockEntry",
    "TimeClockShift",
    "StoreEmployeePasskey",
    "StoreEmployee", "Customer",
    "ReferralCode", "ReferralRedemption",
    # Per-store feature-flag overrides. Must purge before User —
    # ``updated_by`` FKs to user.id.
    "StoreFeatureOverride",
    "TVDisplay",
    # SupportMessage FKs to SupportTicket — purge child first.
    "SupportMessage",
    "SupportTicket",
    "AnnouncementStore",
    # Bell dismissals: user_id is not a FK, so order only matters
    # for the store FK.
    "BellDismissal",
    # The store's invites. Before StoreRole (store_role_id FK).
    "StoreInvite",
    # Store members: the people from other stores who work here.
    # Before User (user_id FK); a doomed user's member rows at OTHER
    # stores go in the user-scoped pre-walk.
    "StoreMember",
    "User",
    # Named access roles (R-3). AFTER User: user.store_role_id FKs
    # store_role, so the referencing rows must be gone first.
    # Permissions FK the role — children before parent.
    "StoreRolePermission", "StoreRole",
]

# Model name → FK column when not literally "store_id".
STORE_FK_OVERRIDES: dict[str, str] = {
    "ReferralCode":       "owner_store_id",
    "ReferralRedemption": "referee_store_id",
}


def _store_owned_models() -> list[tuple[type, str]]:
    """Returns (model_class, fk_column_name) pairs in purge order.

    Built lazily on first call so the Models imports don't fire at
    module-import time — keeps cheap imports of this module (e.g.
    type hints, test introspection of ``STORE_OWNED_MODELS``)
    Flask-free.
    """
    from api.Modules.Audit.Models import OperatorAuditLog, TransferAudit
    from api.Modules.BankSync.Models import (
        BankDailyBalance, BankDailyMatch, BankRule, BankTransaction,
        StripeBankAccount,
    )
    from api.Modules.Batches.Models import ACHBatch, ACHPull, ACHSchedule
    from api.Modules.Billing.Models import (
        ReferralCode, ReferralRedemption, StoreFeatureOverride,
    )
    from api.Modules.Customers.Models import Customer
    from api.Modules.DailyBook.Models import (
        CheckDeposit, DailyDrop, DailyLineItem, DailyReport,
        MoneyServiceSummary, MoneyTransferSummary,
    )
    from api.Modules.Monthly.Models import (
        MonthClose, MonthlyFinancial, MonthlyLineLabel, MonthlyOwnFigure,
        MonthlyPLCategory, ProfitOwner,
    )
    from api.Modules.ReturnChecks.Models import ReturnCheck, ReturnCheckBatch
    from api.Modules.CheckCashing.Models import (
        BadCheck, BadCheckPayment, CashedCheck, CheckCashingSettings,
        CheckCompany, CheckCustomer, CheckCustomerId, CheckDevice,
        CheckPicture, CtrReport,
    )
    from api.Modules.Tenancy.Models import (
        StoreEmployee, StoreInvite, StoreMember, StoreOwnerLink, StoreRole,
        StoreRolePermission, User,
    )
    from api.Modules.TimeClock.Models import (
        StoreEmployeePasskey, TimeClockEntry, TimeClockShift,
    )
    from api.Modules.Lottery.Models import (
        LotteryDayCount, LotteryDaySheet, LotteryGame, LotteryPack,
    )
    from api.Modules.DayClose.Models import (
        Department, DepartmentCommission, DepartmentSale, HourlySale,
        RegisterClose,
    )
    from api.Modules.PosImport.Models import (
        PosAgentCredential, PosAgentPairing, PosBoInBoxFile, PosCashier,
        PosFuelGradeMovement,
        PosItemDaySale, PosItemSalesMovement, PosJournalEvent, PosJournalFile,
        PosMerchandiseCodeMovement,
        PosMerchandiseMap, PosMiscSummaryMovement, PosTaxLevelMovement,
        PosTransaction, PosTransactionLine, PosTransactionTender,
    )
    from api.Modules.Catalog.Models import (
        ItemCategory, ItemCost, ItemCount, PriceBookItem,
        PriceBookItemChange, PriceGroup,
        PurchaseInvoice, PurchaseInvoiceLine, Vendor,
    )
    from api.Modules.StoreBook.Models import (
        DepartmentPastLine, StoreBookAccount, StoreBookLine, StoreDailyEntry,
        StoreDailyEntryOriginal, StoreDailyLineValue, StorePaymentType,
        StoreRegisterBookStart,
    )
    from api.Modules.Fuel.Models import (
        FuelBlendPart, FuelCardFee, FuelDay, FuelDayLine, FuelGrade,
        FuelInvoice, FuelInvoiceLine, FuelPayment, FuelPaymentItem,
    )
    from api.Modules.RetailPL.Models import (
        RetailPLBankLine, RetailPLEntry, RetailPLFigure,
    )
    from api.Modules.Transfers.Models import Transfer
    from api.Modules.Support.Models import SupportMessage, SupportTicket
    from api.Modules.TVDisplay.Models import TVDisplay
    from api.Modules.Announcements.Models import AnnouncementStore
    from api.Modules.Notifications.Models import BellDismissal

    return [
        # Matches FK bank_transaction — before anything else.
        (BankDailyMatch, "store_id"),
        (BankDailyBalance, "store_id"),
        # TransferAudit must purge before Transfer (FK to transfer.id),
        # and StoreEmployee before any row that FKs to it.
        (TransferAudit, "store_id"),
        (OperatorAuditLog, "store_id"),
        (Transfer, "store_id"),
        (ACHPull, "store_id"),
        (ACHSchedule, "store_id"),
        (ACHBatch, "store_id"),
        (DailyReport, "store_id"),
        (DailyDrop, "store_id"),
        (CheckDeposit, "store_id"),
        (DailyLineItem, "store_id"),
        (MoneyTransferSummary, "store_id"),
        (MoneyServiceSummary, "store_id"),
        (ReturnCheck, "store_id"),
        (ReturnCheckBatch, "store_id"),
        # Check cashing: checks FK customers + companies, IDs FK
        # customers — children first. Shared customers/companies were
        # moved to another store first (``rehome_shared_parties``);
        # pictures FK checks, IDs and customers, so they go first.
        # Bad checks FK checks, paybacks FK bad checks; every payback
        # touching the store was moved onto its bad check's store
        # first (``rehome_bad_checks``).
        (CheckPicture, "store_id"),
        (BadCheckPayment, "store_id"),
        (BadCheck, "store_id"),
        # CTRs FK customers; a sibling's report keeps its customer
        # (moved above) and loses the pointer at a deleted login.
        (CtrReport, "store_id"),
        (CashedCheck, "store_id"),
        (CheckDevice, "store_id"),
        (CheckCustomerId, "store_id"),
        (CheckCustomer, "store_id"),
        (CheckCompany, "store_id"),
        (CheckCashingSettings, "store_id"),
        # Lottery: counts FK packs FK games — purge in that order.
        (LotteryDaySheet, "store_id"),
        (LotteryDayCount, "store_id"),
        (LotteryPack, "store_id"),
        (LotteryGame, "store_id"),
        # Day close: sale lines FK closes + departments — lines
        # first; the POS mapping FKs departments too.
        (DepartmentSale, "store_id"),
        (HourlySale, "store_id"),
        (RegisterClose, "store_id"),
        (PosMerchandiseMap, "store_id"),
        # Catalog: invoice lines → invoices → items → vendors,
        # then departments (items FK departments too).
        (ItemCost, "store_id"),
        (ItemCount, "store_id"),
        (PurchaseInvoiceLine, "store_id"),
        (PurchaseInvoice, "store_id"),
        (PriceBookItemChange, "store_id"),
        (PriceBookItem, "store_id"),
        (ItemCategory, "store_id"),
        (PriceGroup, "store_id"),
        (Vendor, "store_id"),
        # The chart of accounts FKs departments — before Department.
        (StoreBookAccount, "store_id"),
        (DepartmentCommission, "store_id"),
        (Department, "store_id"),
        (PosAgentPairing, "store_id"),
        (PosAgentCredential, "store_id"),
        (PosItemDaySale, "store_id"),
        # A staged file's events FK the file — before it.
        (PosJournalEvent, "store_id"),
        (PosJournalFile, "store_id"),
        (PosBoInBoxFile, "store_id"),
        (PosCashier, "store_id"),
        (PosFuelGradeMovement, "store_id"),
        (PosItemSalesMovement, "store_id"),
        (PosMerchandiseCodeMovement, "store_id"),
        (PosMiscSummaryMovement, "store_id"),
        (PosTaxLevelMovement, "store_id"),
        # Originals FK store_daily_entry — children first.
        (StoreDailyEntryOriginal, "store_id"),
        # Line values FK the entry and the store's own line.
        (StoreDailyLineValue, "store_id"),
        (StoreDailyEntry, "store_id"),
        (StoreBookLine, "store_id"),
        (StorePaymentType, "store_id"),
        (StoreRegisterBookStart, "store_id"),
        (DepartmentPastLine, "store_id"),
        (RetailPLEntry, "store_id"),
        (RetailPLBankLine, "store_id"),
        (RetailPLFigure, "store_id"),
        # Fuel book: day lines FK the day and the grade, blend parts
        # FK grades — children first. Invoice lines FK the invoice and
        # the grade.
        # Payment items FK the payment, invoices and fees.
        (FuelPaymentItem, "store_id"),
        (FuelPayment, "store_id"),
        (FuelCardFee, "store_id"),
        (FuelInvoiceLine, "store_id"),
        (FuelInvoice, "store_id"),
        (FuelDayLine, "store_id"),
        (FuelDay, "store_id"),
        (FuelBlendPart, "store_id"),
        (FuelGrade, "store_id"),
        # Lines + tenders FK pos_transaction — children first.
        (PosTransactionLine, "store_id"),
        (PosTransactionTender, "store_id"),
        (PosTransaction, "store_id"),
        # BankTransaction + BankRule must purge before StripeBankAccount
        # — both FK to it.
        (MonthlyFinancial, "store_id"),
        (MonthlyLineLabel, "store_id"),
        (MonthlyPLCategory, "store_id"),
        (MonthlyOwnFigure, "store_id"),
        (MonthClose, "store_id"),
        (ProfitOwner, "store_id"),
        (BankRule, "store_id"),
        (BankTransaction, "store_id"),
        (StripeBankAccount, "store_id"),
        (StoreOwnerLink, "store_id"),
        # TimeClockEntry + TimeClockShift + StoreEmployeePasskey FK
        # to StoreEmployee, so all purge before the roster table
        # empties.
        (TimeClockEntry, "store_id"),
        (TimeClockShift, "store_id"),
        (StoreEmployeePasskey, "store_id"),
        (StoreEmployee, "store_id"),
        (Customer, "store_id"),
        # Referral tables key on a different column.
        (ReferralCode, "owner_store_id"),
        (ReferralRedemption, "referee_store_id"),
        # Feature-flag overrides — before User (updated_by FK).
        (StoreFeatureOverride, "store_id"),
        # TVDisplay (store-keyed) — children handled by the explicit
        # chain in the purge function. Listing it here covers the
        # parent row itself.
        (TVDisplay, "store_id"),
        # SupportMessage FKs to SupportTicket — child purges first.
        (SupportMessage, "store_id"),
        (SupportTicket, "store_id"),
        # Announcement targeting rows — drop the store's targeting
        # links (the Announcement rows themselves are global, not
        # store-owned, so they survive).
        (AnnouncementStore, "store_id"),
        (BellDismissal, "store_id"),
        # The store's invites — before StoreRole (store_role_id FK).
        (StoreInvite, "store_id"),
        # Store members — before User (user_id FK).
        (StoreMember, "store_id"),
        (User, "store_id"),
        # Named access roles — AFTER User (user.store_role_id FKs
        # store_role); permission rows FK the role, so they go first.
        (StoreRolePermission, "store_id"),
        (StoreRole, "store_id"),
    ]


def _expired_stores(db: Session, now: datetime) -> list[Any]:
    """Stores that crossed their retention deadline."""
    from api.Modules.Tenancy.Models import Store
    return (
        db.query(Store)
          .filter(
              Store.plan == "inactive",
              Store.data_retention_until.isnot(None),
              Store.data_retention_until <= now,
          )
          .all()
    )


def _purge_user_scoped_rows(db: Session, store_id: int) -> None:
    """Wipe every row that FKs to a doomed User before the User rows
    themselves are deleted by the generic loop.

    On Postgres (prod) a User delete raises a FK violation if any
    child row still references it; the whole store's purge
    transaction then rolls back and the cron retries forever, so the
    store never gets purged. SQLite (dev/tests) is FK-permissive and
    hides this — see tests/Modules/Billing/test_retention_purge.py
    which asserts the full child-table sweep so it can't regress.

    Two strategies:
      * hard-delete the auth/session rows (RecoveryCode,
        PasswordResetToken, RefreshToken, Passkey, LoginEvent,
        TrustedBrowser) and
        the push subscriptions — they're worthless once the user is
        gone and their FKs are NOT NULL, so nulling isn't an option;
      * null the nullable EmailEvent.user_id so the delivery history
        survives for post-purge forensics without blocking the
        delete; likewise OwnerConnectCode.used_by_store_id /
        used_by_user_id, so the owner's code history survives.
    """
    from api.Modules.Announcements.Models import PushSubscription
    from api.Modules.Auth.Models import (
        LoginEvent, Passkey, PasswordResetToken, RecoveryCode, RefreshToken,
        TrustedBrowser,
    )
    from api.Modules.Tenancy.Models import (
        OwnerConnectCode, StoreEmployee, StoreMember, User,
    )
    from api.Modules.Webhooks.Models import EmailEvent
    # An owner connect code this store redeemed keeps its owner's
    # history; only the pointers at the doomed store / admin go.
    (
        db.query(OwnerConnectCode)
          .filter(OwnerConnectCode.used_by_store_id == store_id)
          .update({"used_by_store_id": None}, synchronize_session=False)
    )
    user_ids = [
        uid for (uid,) in
        db.query(User.id).filter_by(store_id=store_id).all()
    ]
    if not user_ids:
        return
    (
        db.query(OwnerConnectCode)
          .filter(OwnerConnectCode.used_by_user_id.in_(user_ids))
          .update({"used_by_user_id": None}, synchronize_session=False)
    )
    # NOT-NULL FK children — delete outright. RefreshToken carries a
    # self-FK (rotated_to_id → refresh_token.id) but every link in a
    # rotation chain belongs to the same user, so a single bulk
    # delete covers both ends in one statement (Postgres NO ACTION
    # checks at statement end).
    for model in (
        RecoveryCode, PasswordResetToken, RefreshToken, Passkey,
        LoginEvent, PushSubscription, TrustedBrowser,
        # A doomed person's member rows at OTHER stores: they stop
        # working there with the login.
        StoreMember,
    ):
        # getattr keeps the loop generic without tripping mypy's
        # "type[Base] has no attribute user_id" on the union type.
        (
            db.query(model)
              .filter(getattr(model, "user_id").in_(user_ids))
              .delete(synchronize_session=False)
        )
    # Their line on ANOTHER store's Employees page is that store's: it
    # stays, switched off and without a login.
    (
        db.query(StoreEmployee)
          .filter(StoreEmployee.user_id.in_(user_ids),
                  StoreEmployee.store_id != store_id)
          .update({"user_id": None, "is_active": False},
                  synchronize_session=False)
    )
    # EmailEvent.user_id is a nullable FK; null it so the event
    # history (useful for post-purge forensics) doesn't block the
    # User delete.
    (
        db.query(EmailEvent)
          .filter(EmailEvent.user_id.in_(user_ids))
          .update({"user_id": None}, synchronize_session=False)
    )


def _purge_tv_display_chain(db: Session, store_id: int) -> None:
    """Walk the TV display chain top-down so FK constraints don't
    reject the deletes on Postgres.

    Chain:
        TVDisplay (store-keyed)
          ↳ TVDisplayCountry      (display_id)
          ↳ TVDisplayPayoutBank   (country_id)
          ↳ TVDisplayRate         (bank_id)
          ↳ TVPairing             (display_id)
          ↳ TVPendingPair         (claimed_pairing_id → TVPairing)

    The TVDisplay row itself is wiped by the generic loop in
    `STORE_OWNED_MODELS`.
    """
    from api.Modules.TVDisplay.Models import (
        TVDisplay,
        TVDisplayCountry,
        TVDisplayPayoutBank,
        TVDisplayRate,
        TVPairing,
        TVPendingPair,
    )
    display_ids = [
        d for (d,) in
        db.query(TVDisplay.id).filter_by(store_id=store_id).all()
    ]
    if not display_ids:
        return
    # TVPendingPair references TVPairing.id; wipe matching pending
    # rows first.
    doomed_pairing_ids = [
        p for (p,) in
        db.query(TVPairing.id)
          .filter(TVPairing.display_id.in_(display_ids))
          .all()
    ]
    if doomed_pairing_ids:
        (
            db.query(TVPendingPair)
              .filter(
                  TVPendingPair.claimed_pairing_id.in_(
                      doomed_pairing_ids,
                  )
              )
              .delete(synchronize_session=False)
        )
    (
        db.query(TVPairing)
          .filter(TVPairing.display_id.in_(display_ids))
          .delete(synchronize_session=False)
    )
    country_ids = [
        c for (c,) in
        db.query(TVDisplayCountry.id)
          .filter(TVDisplayCountry.display_id.in_(display_ids))
          .all()
    ]
    if country_ids:
        bank_ids = [
            b for (b,) in
            db.query(TVDisplayPayoutBank.id)
              .filter(TVDisplayPayoutBank.country_id.in_(country_ids))
              .all()
        ]
        if bank_ids:
            (
                db.query(TVDisplayRate)
                  .filter(TVDisplayRate.bank_id.in_(bank_ids))
                  .delete(synchronize_session=False)
            )
        (
            db.query(TVDisplayPayoutBank)
              .filter(TVDisplayPayoutBank.country_id.in_(country_ids))
              .delete(synchronize_session=False)
        )
    (
        db.query(TVDisplayCountry)
          .filter(TVDisplayCountry.display_id.in_(display_ids))
          .delete(synchronize_session=False)
    )


def _purge_return_check_payments(db: Session, store_id: int) -> None:
    """Wipe repayment installments before their parent ReturnCheck
    rows die in the generic loop. ``ReturnCheckPayment`` carries no
    ``store_id`` of its own (keyed by ``return_check_id``), so the
    registry can't reach it — on Postgres the ReturnCheck delete
    would FK-violate and abort the store's purge transaction.
    Same child-before-parent story as SupportMessage/SupportTicket,
    just via an explicit pre-walk because of the missing store key."""
    from api.Modules.ReturnChecks.Models import ReturnCheck, ReturnCheckPayment
    check_ids = [
        cid for (cid,) in
        db.query(ReturnCheck.id).filter_by(store_id=store_id).all()
    ]
    if not check_ids:
        return
    (
        db.query(ReturnCheckPayment)
          .filter(ReturnCheckPayment.return_check_id.in_(check_ids))
          .delete(synchronize_session=False)
    )


def _purge_store_owned_rows(db: Session, store_id: int) -> None:
    """Loop the static ``STORE_OWNED_MODELS`` registry, wiping every
    row owned by this store. The registry holds (model, fk_column)
    pairs so the purge walk doesn't depend on a getattr indirection
    through ``app.py``."""
    for model, fk in _store_owned_models():
        (
            db.query(model)
              .filter_by(**{fk: store_id})
              .delete(synchronize_session=False)
        )
    # The store's permission rows go in the same transaction as the
    # rest of its data; this worker reloads its policy after the
    # caller's commit (api/Core/Permissions).
    from api.Core.Permissions import purge_store_rows
    purge_store_rows(store_id, session=db)


def retention_purge_dry_run(db: Session) -> dict[str, Any]:
    """Preview what ``purge_expired_stores`` would delete on its next
    run. Read-only — no mutations, no commit.

    Walks the same `_expired_stores` filter the real purge uses, then
    for each doomed store counts rows in every model the cascade
    would touch (the user-scoped pre-walk targets + the
    ``STORE_OWNED_MODELS`` registry). The TV display chain isn't
    enumerated row-by-row — that walk is best characterised by the
    ``TVDisplay`` row count, which is sufficient for "is anything
    here?" preview purposes.

    Useful as a sanity check before re-enabling the daily purge cron
    after a retention-clock fix, and as a "would-die-today" report
    the superadmin can pull any time.
    """
    from api.Modules.Announcements.Models import PushSubscription
    from api.Modules.Auth.Models import (
        LoginEvent, Passkey, PasswordResetToken, RecoveryCode, RefreshToken,
    )
    from api.Modules.Tenancy.Models import User
    now = utc_now()
    expired = _expired_stores(db, now)
    stores_report: list[dict[str, Any]] = []
    total_child_rows = 0

    for s in expired:
        row_counts: dict[str, int] = {}

        # User-scoped child tables (cleared by _purge_user_scoped_rows
        # before the User row itself is deleted).
        user_ids = [
            uid for (uid,) in
            db.query(User.id).filter_by(store_id=s.id).all()
        ]
        if user_ids:
            for user_model in (
                RecoveryCode, PasswordResetToken, RefreshToken, Passkey,
                LoginEvent, PushSubscription,
            ):
                user_n = (
                    db.query(user_model)
                      .filter(getattr(user_model, "user_id").in_(user_ids))
                      .count()
                )
                if user_n > 0:
                    row_counts[user_model.__name__] = user_n

        # Generic store-keyed registry.
        for store_model, fk in _store_owned_models():
            store_n = (
                db.query(store_model)
                  .filter_by(**{fk: s.id})
                  .count()
            )
            if store_n > 0:
                row_counts[store_model.__name__] = store_n

        store_total = sum(row_counts.values())
        total_child_rows += store_total
        stores_report.append({
            "store_id":             s.id,
            "name":                 s.name or "",
            "slug":                 s.slug or "",
            "canceled_at":          s.canceled_at.isoformat() if s.canceled_at else "",
            "data_retention_until": s.data_retention_until.isoformat() if s.data_retention_until else "",
            "row_count":            store_total,
            "row_counts":           row_counts,
        })

    return {
        "now":              now.isoformat(),
        "store_count":      len(expired),
        "total_child_rows": total_child_rows,
        "stores":           stores_report,
    }


def _rehome_check_cashing_parties(db: Session, store_id: int) -> None:
    """A check customer or company another store under the same owner
    cashed checks for moves there instead of being purged, so that
    store's cashed checks keep their FKs."""
    from api.Modules.CheckCashing.Services.cashing import rehome_shared_parties
    from api.Modules.CheckCashing.Services.bad_checks import rehome_bad_checks
    from api.Modules.CheckCashing.Services.pictures import rehome_pictures
    rehome_shared_parties(db, store_id)
    rehome_pictures(db, store_id)
    rehome_bad_checks(db, store_id)


def start_lapsed_trial_clocks(db: Session) -> int:
    """Give every lapsed trial its data-deletion clock (owner,
    2026-12-18; ``start_lapsed_trial_clock``). Runs first in the daily
    clean-up, in its own commit, so the stamps stay even if a purge
    after it fails. A store stamped here has 180 days left, so the
    same run never deletes it. Returns how many were stamped."""
    from api.Modules.Billing.Services.cancellation import (
        start_lapsed_trial_clock,
    )
    from api.Modules.Tenancy.Models import Store
    now = utc_now()
    lapsed = (
        db.query(Store)
          .filter(
              Store.plan == "trial",
              Store.grace_ends_at.isnot(None),
              Store.grace_ends_at <= now,
              Store.data_retention_until.is_(None),
              Store.canceled_at.is_(None),
          )
          .all()
    )
    stamped = sum(1 for s in lapsed if start_lapsed_trial_clock(s))
    if stamped:
        db.commit()
    return stamped


def purge_expired_stores(db: Session) -> int:
    """Hard-delete inactive stores whose retention window has
    elapsed. Returns the count purged.

    Commits when at least one store was purged. The whole walk is
    transactional — a partial-purge crash rolls back, the cron
    job retries on the next run.
    """
    start_lapsed_trial_clocks(db)
    now = utc_now()
    expired = _expired_stores(db, now)
    purged = 0
    for store in expired:
        _purge_user_scoped_rows(db, store.id)
        _purge_tv_display_chain(db, store.id)
        _purge_return_check_payments(db, store.id)
        _rehome_check_cashing_parties(db, store.id)
        _purge_store_owned_rows(db, store.id)
        db.delete(store)
        purged += 1
    if purged:
        db.commit()
    return purged

"""FastAPI app factory + router mounting.

This is the production entry point — ``asgi.py`` routes
``/api/v2/*`` here at the ASGI layer. Flask was retired in
PR #550; the historical strangler-fig dispatcher is gone.

Two ways this app gets exercised:

1. **Mounted by ``asgi.py``:** the top-level ASGI router strips
   the ``/api/v2`` prefix before forwarding, so route paths inside
   FastAPI are RELATIVE — ``/health``, not ``/api/v2/health``. We
   set ``root_path`` on the FastAPI app so OpenAPI URLs still
   reflect the mount point.

2. **Standalone (for direct uvicorn / tests):** routes live at the
   same paths but the prefix lives in the request URL the client
   sends.

Rule: never put ``/api/v2`` in a FastAPI route declaration. The
mount or the OpenAPI ``root_path`` carry it.
"""
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Core.Responses import HealthResponse, MaintenanceState

from api.Core.Config import settings
from api.Core.Observability import (
    RequestIDMiddleware, init_logging, init_sentry,
)


def _register_routers(app: FastAPI) -> None:
    """Mount every module's APIRouter.

    Modules are imported lazily so a broken module doesn't block the
    whole app. Order doesn't matter — routers are pure mounts.
    """
    from api.Modules.Reports.Controllers import router as reports_router
    app.include_router(reports_router, prefix="/reports", tags=["reports"])

    from api.Modules.Customers.Controllers import router as customers_router
    app.include_router(customers_router, prefix="/customers", tags=["customers"])

    from api.Modules.Transfers.Controllers import router as transfers_router
    app.include_router(transfers_router, prefix="/transfers", tags=["transfers"])

    # BankSync mounted under /bank/* (matches the legacy URL space —
    # bank-sync, bank-rules, and per-account UI all share this prefix).
    from api.Modules.BankSync.Controllers import router as banksync_router
    app.include_router(banksync_router, prefix="/bank", tags=["bank"])
    # Bank transactions matched to daily book entries.
    from api.Modules.BankSync.Controllers.matching import (
        router as bank_matching_router,
    )
    app.include_router(bank_matching_router, prefix="/bank", tags=["bank"])
    from api.Modules.BankSync.Controllers.returned import (
        router as bank_returned_router,
    )
    app.include_router(bank_returned_router, prefix="/bank", tags=["bank"])
    from api.Modules.BankSync.Controllers.vendor_invoices import (
        router as bank_vendor_invoices_router,
    )
    app.include_router(
        bank_vendor_invoices_router, prefix="/bank", tags=["bank"])

    from api.Modules.Auth.Controllers import router as auth_router
    app.include_router(auth_router, prefix="/auth", tags=["auth"])
    from api.Modules.Auth.Controllers.invites import (
        router as auth_invites_router,
    )
    app.include_router(auth_invites_router, prefix="/auth", tags=["auth"])

    from api.Modules.DailyBook.Controllers import router as dailybook_router
    app.include_router(dailybook_router, prefix="/daily", tags=["daily"])


    from api.Modules.DayClose.Controllers import router as dayclose_router
    app.include_router(dayclose_router)

    from api.Modules.PosImport.Controllers import router as posimport_router
    app.include_router(posimport_router)

    # A superadmin signed in as a store: its register's files (GET only).
    from api.Modules.Developer.Controllers import router as developer_router
    app.include_router(developer_router)

    from api.Modules.StoreBook.Controllers import router as storebook_router
    app.include_router(storebook_router)

    # The fuel book (Retail; a store's ``fuel_book`` switch turns it off).
    from api.Modules.Fuel.Controllers import router as fuel_router
    app.include_router(fuel_router)

    # The store's retail profit and loss, read from its books.
    from api.Modules.RetailPL.Controllers import router as retail_pl_router
    app.include_router(retail_pl_router)
    # The Daily book's Expenses tab, and the names it uses.
    from api.Modules.RetailPL.Controllers.expenses import router as expenses_router
    app.include_router(expenses_router)

    from api.Modules.Catalog.Controllers import router as catalog_router
    app.include_router(catalog_router)
    from api.Modules.Catalog.Controllers.stock import router as stock_router
    app.include_router(stock_router)
    from api.Modules.Catalog.Controllers.invoices import (
        router as invoices_router,
    )
    app.include_router(invoices_router)

    from api.Modules.CheckCashing.Controllers import router as check_cashing_router
    app.include_router(check_cashing_router)
    from api.Modules.CheckCashing.Controllers.checks import (
        router as check_cashing_checks_router,
    )
    app.include_router(check_cashing_checks_router)
    from api.Modules.CheckCashing.Controllers.corrections import (
        router as check_cashing_corrections_router,
    )
    app.include_router(check_cashing_corrections_router)
    from api.Modules.CheckCashing.Controllers.device import (
        platform_router as check_cashing_platform_router,
        router as check_cashing_device_router,
    )
    app.include_router(check_cashing_device_router)
    app.include_router(check_cashing_platform_router)
    from api.Modules.CheckCashing.Controllers.pictures import (
        router as check_cashing_pictures_router,
    )
    app.include_router(check_cashing_pictures_router)
    from api.Modules.CheckCashing.Controllers.bad_checks import (
        router as check_cashing_bad_checks_router,
    )
    app.include_router(check_cashing_bad_checks_router)
    from api.Modules.CheckCashing.Controllers.ctr import (
        router as check_cashing_ctr_router,
    )
    app.include_router(check_cashing_ctr_router)
    from api.Modules.CheckCashing.Controllers.reports import (
        router as check_cashing_reports_router,
    )
    app.include_router(check_cashing_reports_router)

    from api.Modules.Batches.Controllers import router as batches_router
    from api.Modules.Batches.Controllers.ach import router as ach_router
    # Before the batches router: its "/{batch_id}" would take "/ach".
    app.include_router(ach_router, prefix="/batches", tags=["batches"])
    app.include_router(batches_router, prefix="/batches", tags=["batches"])

    from api.Modules.Monthly.Controllers import router as monthly_router
    app.include_router(monthly_router, prefix="/monthly", tags=["monthly"])

    from api.Modules.ReportImport.Controllers import (
        router as report_import_router,
    )
    app.include_router(
        report_import_router, prefix="/report-import", tags=["report-import"],
    )

    from api.Modules.Admin.Controllers import router as admin_router
    app.include_router(admin_router, prefix="/admin", tags=["admin"])
    from api.Modules.Admin.Controllers.invites import (
        router as admin_invites_router,
    )
    app.include_router(admin_invites_router, prefix="/admin", tags=["admin"])
    from api.Modules.Admin.Controllers.money_services import (
        router as admin_money_services_router,
    )
    app.include_router(
        admin_money_services_router, prefix="/admin", tags=["admin"],
    )

    from api.Modules.TimeClock.Controllers import (
        admin_router as timeclock_admin_router,
        router as timeclock_router,
    )
    app.include_router(
        timeclock_router, prefix="/timeclock", tags=["timeclock"],
    )
    # Admin-side payroll history mounted at /admin/timeclock so
    # the SPA + the sidebar nav both point to the same prefix
    # as the rest of the admin payroll surface.
    app.include_router(
        timeclock_admin_router, prefix="/admin", tags=["timeclock"],
    )

    from api.Modules.ReturnChecks.Controllers import (
        router as return_checks_router,
    )
    app.include_router(
        return_checks_router,
        prefix="/return-checks",
        tags=["return-checks"],
    )

    from api.Modules.Support.Controllers import router as support_router
    app.include_router(support_router, prefix="/tickets", tags=["support"])

    from api.Modules.Notifications.Controllers import (
        router as notifications_router,
    )
    app.include_router(
        notifications_router, prefix="/notifications", tags=["notifications"],
    )

    from api.Modules.Superadmin.Controllers import (
        router as superadmin_router,
    )
    app.include_router(
        superadmin_router, prefix="/superadmin", tags=["superadmin"],
    )
    # Platform staff: staff roles and staff logins (api/Modules/Staff).
    from api.Modules.Staff.Controllers import router as staff_router
    app.include_router(staff_router, prefix="/superadmin", tags=["superadmin"])

    from api.Modules.Billing.Controllers import router as billing_router
    app.include_router(billing_router, prefix="/billing", tags=["billing"])

    from api.Modules.Announcements.Controllers import (
        router as announcements_router,
    )
    app.include_router(
        announcements_router, prefix="/announcements", tags=["announcements"],
    )

    from api.Modules.FeatureFlags.Controllers import (
        router as feature_flags_router,
    )
    app.include_router(
        feature_flags_router,
        prefix="/feature-flags",
        tags=["feature-flags"],
    )

    from api.Modules.TVDisplay.Controllers import (
        router as tv_display_router,
    )
    app.include_router(
        tv_display_router, prefix="/tv-display", tags=["tv-display"],
    )

    from api.Modules.Dashboard.Controllers import (
        router as dashboard_router,
    )
    app.include_router(
        dashboard_router, prefix="/dashboard", tags=["dashboard"],
    )

    # Webhooks reach FastAPI directly via asgi.py's /webhooks/*
    # forwarder (so existing provider URLs keep working without a
    # /api/v2 prefix), and are also reachable via /api/v2/webhooks/*.
    from api.Modules.Webhooks.Controllers import (
        router as webhooks_router,
    )
    app.include_router(
        webhooks_router, prefix="/webhooks", tags=["webhooks"],
    )


def create_app() -> FastAPI:
    """Build and return the FastAPI app.

    Doing this in a factory rather than a module-level singleton so
    tests can build fresh apps with overridden dependencies (e.g. an
    in-memory DB session) without polluting the production instance.
    """
    init_logging()
    init_sentry()
    # Initialize the Stripe SDK key once per process.  The legacy
    # `app.py` set `stripe.api_key` at module top; the FastAPI
    # cutover lost that line, which is why fresh `billing_portal.
    # Session.create` calls were failing with "No API key provided"
    # on production until the env var got rediscovered the hard way.
    from api.Modules.Billing.Services.config import init_stripe
    init_stripe()

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        """Boot-time DB init runs once at uvicorn startup.

        ``api.Core.Boot.init_db`` is idempotent — Alembic upgrade +
        index safety-net + legacy backfills + seed data.
        """
        if not os.environ.get("DINEROBOOK_SKIP_INIT_DB"):
            from api.Core.Boot import init_db
            init_db()
        yield

    app = FastAPI(
        title="DineroBook API",
        lifespan=_lifespan,
        version="2.0.0",
        description="DineroBook FastAPI backend.",
        # `root_path` tells FastAPI it's mounted under this prefix
        # (set by asgi.py), so generated OpenAPI URLs include
        # /api/v2 even though our route declarations don't.
        root_path=settings.api_prefix,
        # OpenAPI docs at /api/v2/docs and /api/v2/redoc — the
        # docs_url here is RELATIVE to the route base; root_path
        # makes the rendered links absolute.
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    app.add_middleware(RequestIDMiddleware)

    from api.Core.Observability.security_headers import SecurityHeadersMiddleware
    app.add_middleware(SecurityHeadersMiddleware)

    # Subscription enforcement (W-1). Middleware, not a per-route
    # dependency: this way a write endpoint added later is covered
    # without anyone remembering to decorate it. Refuses WRITES from
    # stores whose trial has elapsed; reads always pass so a lapsed
    # operator can still see and export their own books.
    from api.Core.Subscription import SubscriptionGateMiddleware
    app.add_middleware(SubscriptionGateMiddleware)

    # Maintenance mode refuses store logins' writes while the
    # superadmin's switch is on (owner, 2026-12-18).
    from api.Core.Maintenance import MaintenanceWriteGate
    app.add_middleware(MaintenanceWriteGate)

    # Rate limiting (BACKLOG D6). slowapi reads its storage backend
    # from RATELIMIT_STORAGE_URI (Redis in prod, in-memory in dev/CI).
    # The module-level singleton lives in api/Core/RateLimit.py so
    # per-route decorators in controllers can import it without
    # depending on this factory's lifecycle.
    from slowapi.errors import RateLimitExceeded
    from slowapi.middleware import SlowAPIMiddleware
    from starlette.responses import JSONResponse

    from api.Core.RateLimit import limiter as slow_limiter

    app.state.limiter = slow_limiter
    app.add_middleware(SlowAPIMiddleware)

    @app.exception_handler(RateLimitExceeded)
    async def _rate_limit_handler(request, exc):
        """Per-route 429 envelope. Keeps body shape consistent
        with the FastAPI default (`detail`) so the SPA's existing
        `api()` wrapper renders it as the standard error message."""
        return JSONResponse(
            status_code=429,
            content={
                "detail": (
                    "Too many requests — try again in a moment."
                ),
                "limit": str(exc.detail) if hasattr(exc, "detail") else "",
            },
        )

    from fastapi.exceptions import RequestValidationError
    from fastapi.exception_handlers import request_validation_exception_handler

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request, exc):
        """FastAPI's own 422, except that a NaN / Infinity the client
        sent is echoed back as text: the default handler puts the raw
        value in ``input`` and JSON cannot carry it, so a refused
        "NaN" amount turned into a 500 (2026-10-21)."""
        return await request_validation_exception_handler(
            request, RequestValidationError(
                _finite_only(exc.errors()), body=exc.body,
            ),
        )

    @app.get(
        "/health", tags=["meta"], response_model=None,
        responses={200: {"model": HealthResponse}},
    )
    def health() -> dict:
        """Tiny liveness probe — 200 + JSON envelope so the load
        balancer can confirm the app is reachable."""
        return {"status": "ok", "version": app.version}

    @app.get(
        "/maintenance-status", tags=["meta"], response_model=None,
        responses={200: {"model": MaintenanceState}},
    )
    @slow_limiter.limit("120/minute")
    def maintenance_status(
        request: Request, db: Session = Depends(get_db),
    ) -> dict:
        """Public (no auth) — returns maintenance mode state so the
        SPA can show a banner without a separate superadmin call.
        Rate limited per address (invariant 20): every open tab asks
        about once a minute, so the limit only bites a flood."""
        try:
            from api.Modules.Superadmin.Models import get_setting
            enabled = get_setting(db, "maintenance_mode", "false") == "true"
            message = get_setting(db, "maintenance_message", "")
        except Exception:
            enabled = False
            message = ""
        return {"enabled": enabled, "message": message}

    _register_routers(app)
    return app


# Module-level instance for `uvicorn api.main:api_app` (used by the
# `asgi.py` top-level router).
api_app = create_app()


def _finite_only(value):
    """``value`` with every non-finite float replaced by its text
    (``nan`` / ``inf`` / ``-inf``), so the 422 body serialises."""
    import math
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _finite_only(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite_only(v) for v in value]
    return value

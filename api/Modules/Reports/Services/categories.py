"""Report Center taxonomy + URL resolution.

Two data tables + two pure helpers:

  - :data:`REPORT_CATEGORIES` — admin / owner Report Center
    (``/app/reports`` + ``/app/owner/reports``).
  - :data:`STORE_REPORT_CATEGORIES` — the store (Retail) Report
    Center. (The superadmin's platform reports were removed,
    2026-12-04.)
  - :func:`url_from_endpoint(name)` — derives the public SPA URL
    from the report's slug-style endpoint name (e.g.
    ``report_sales_by_company`` → ``/reports/sales-by-company``).
  - :func:`resolved_categories(registry, endpoint_prefix="")` —
    walks a registry, fills in each entry's ``url`` + ``status``
    fields so the React Report Center can render directly.

Pure — no DB / framework / context dependency.
"""
from __future__ import annotations

from typing import Any


REPORT_CATEGORIES: list[dict[str, Any]] = [
    {
        "key":   "sales",
        "label": "Sales",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="20" x2="12" y2="10"/><line x1="18" y1="20" x2="18" y2="4"/><line x1="6" y1="20" x2="6" y2="16"/></svg>',
        "reports": [
            {"key": "sales_by_company",
             "label": "Sales by company",
             "description": "Volume, fees, and federal tax split between Intermex, Maxi, and Barri.",
             "endpoint": "report_sales_by_company"},
            {"key": "sales_by_service",
             "label": "Sales by service type",
             "description": "Money Transfer vs. Bill Payment vs. Top Up vs. Recharge — volume and count.",
             "endpoint": "report_sales_by_service_type"},
            {"key": "sales_by_employee",
             "label": "Sales by employee",
             "description": "Per-employee transfer count and total volume.",
             "endpoint": "report_sales_by_employee"},
            {"key": "cashier_productivity",
             "label": "Cashier productivity",
             "description": "Volume + count per cashier on duty (the 'Processed by' selection on each transfer).",
             "endpoint": "report_cashier_productivity"},
            {"key": "top_customers",
             "label": "Top customers by volume",
             "description": "Senders who moved the most in the period.",
             "endpoint": "report_top_customers"},
        ],
    },
    {
        "key":   "financial",
        "label": "Financial",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>',
        "reports": [
            {"key": "ach_volume",
             "label": "ACH volume",
             "description": "Daily ACH batches and totals per remittance company.",
             "endpoint": "report_ach_volume"},
            {"key": "bank_charges",
             "label": "Bank charges by account",
             "description": "Per-account charges aggregated for the period.",
             "endpoint": "report_bank_charges_by_account"},
            {"key": "period_comparison",
             "label": "Period comparison",
             "description": "Side-by-side metrics vs. the prior period of the same length.",
             "endpoint": "report_period_comparison"},
            {"key": "fees_vs_tax",
             "label": "Fees vs. federal tax",
             "description": "Store revenue (fees) vs. ACH-bound federal tax.",
             "endpoint": "report_fees_vs_tax"},
        ],
    },
    {
        "key":   "operations",
        "label": "Operations",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/></svg>',
        "reports": [
            {"key": "returned_checks_status",
             "label": "Returned check status",
             "description": "Open, recovered, and lost returned checks for a period.",
             "endpoint": "report_returned_check_status"},
            {"key": "bank_txn_breakdown",
             "label": "Bank transactions breakdown",
             "description": "Synced bank-feed rows summarised by category.",
             "endpoint": "report_bank_txn_breakdown"},
            {"key": "daily_drops",
             "label": "Daily drops",
             "description": "Cash drops by day across the period.",
             "endpoint": "report_daily_drops"},
            {"key": "check_deposits",
             "label": "Check deposits",
             "description": "Deposit log totalled by day across the period.",
             "endpoint": "report_check_deposits"},
        ],
    },
    {
        "key":   "customers",
        "label": "Customers",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
        "reports": [
            {"key": "top_senders",
             "label": "Top senders",
             "description": "Most-active senders by transaction count.",
             "endpoint": "report_top_senders"},
            {"key": "top_recipients",
             "label": "Top recipients",
             "description": "Most-paid recipients across all senders.",
             "endpoint": "report_top_recipients"},
            {"key": "by_country",
             "label": "By destination country",
             "description": "Volume + count grouped by recipient country.",
             "endpoint": "report_by_destination_country"},
            {"key": "new_vs_returning",
             "label": "New vs. returning senders",
             "description": "First-time senders against repeat customers in the period.",
             "endpoint": "report_new_vs_returning"},
        ],
    },
    {
        "key":   "audit",
        "label": "Audit",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="9" y1="13" x2="15" y2="13"/><line x1="9" y1="17" x2="13" y2="17"/></svg>',
        "reports": [
            {"key": "high_value_transfers",
             "label": "High-value transfers",
             "description": "Transfers above a configurable threshold (default $1,000).",
             "endpoint": "report_high_value_transfers"},
            {"key": "employee_activity",
             "label": "Employee activity",
             "description": "Per-employee transfers, totals, cancelled count, and last activity.",
             "endpoint": "report_employee_activity"},
            {"key": "bank_rule_audit",
             "label": "Bank rule audit log",
             "description": "Which rule auto-categorised which transaction.",
             "endpoint": "report_bank_rule_audit"},
            {"key": "cancelled_transfers",
             "label": "Cancelled transfers",
             "description": "Transfers cancelled or rejected within the period.",
             "endpoint": "report_cancelled_transfers"},
        ],
    },
]


# ── Store (back-office) Report Center ───────────────────────
#
# The retail-pivot counterpart to REPORT_CATEGORIES: day-close,
# lottery, price-book, and store-accounting surfaces, kept fully
# separate from the MSB reports (owner directive — MSB and
# back-office must not blur). Served by the same index route via
# ``?collection=store``; ready rows carry literal SPA ``url``s
# (no /app basename — the React Report Center adds it), rows
# without a url render as Coming soon.

STORE_REPORT_CATEGORIES: list[dict[str, Any]] = [
    {
        "key":   "store_sales",
        "label": "Store sales",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="20" x2="12" y2="10"/><line x1="18" y1="20" x2="18" y2="4"/><line x1="6" y1="20" x2="6" y2="16"/></svg>',
        "reports": [
            {"key": "day_close_summary",
             "label": "Daily book",
             "description": "Sales, tenders, deposits, register totals, and the day's over/short.",
             "url": "/store-book"},
            {"key": "item_movement",
             "label": "Item movement",
             "description": "Top sellers — per-item quantity and dollars from register journal data.",
             "url": "/store-reports/item-movement"},
            {"key": "department_trends",
             "label": "Department sales trends",
             "description": "Department mix over time across register closes."},
            {"key": "fuel_by_grade",
             "label": "Fuel sales by grade",
             "description": "Gallons and dollars per grade from register journal data."},
        ],
    },
    {
        "key":   "lottery",
        "label": "Lottery",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 9V7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2 2 0 0 0 0 6v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-6z"/><path d="M13 5v2"/><path d="M13 11v2"/><path d="M13 17v2"/></svg>',
        "reports": [
            {"key": "lottery_day_counts",
             "label": "Lottery day counts",
             "description": "Tickets sold and value per pack from the day-close counts.",
             "url": "/lottery"},
            {"key": "pack_settlement",
             "label": "Pack settlement history",
             "description": "Settled and returned packs over a period."},
        ],
    },
    {
        "key":   "price_book",
        "label": "Price book",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.6 13.4L11 3H4v7l9.6 10.4a2 2 0 0 0 2.8 0l4.2-4.2a2 2 0 0 0 0-2.8z"/><path d="M7.5 6.5h.01"/></svg>',
        "reports": [
            {"key": "price_book_items",
             "label": "Price book",
             "description": "Every item with scan code, price, cost, department, and vendor.",
             "url": "/price-book"},
            {"key": "margin_by_department",
             "label": "Margin by department",
             "description": "Retail vs. cost margins rolled up per department."},
        ],
    },
    {
        "key":   "store_accounting",
        "label": "Accounting",
        "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>',
        "reports": [
            {"key": "journal_entries",
             "label": "Journal entries export",
             "description": "One balanced double-entry per business day (CSV) — imports into QuickBooks or Xero.",
             "url": "/admin/data-export"},
        ],
    },
]


# ── Admin-store-only Report Center entries ──────────────────
#
# These surface pages that live OUTSIDE the /reports drilldown family
# (the month-keyed P&L, the operator audit log, the CSV export
# catalog) inside the store admin's Report Center, so "Reports" is the
# single place to find everything. They carry literal SPA `url`s
# (no /app basename — the React Report Center adds it via `to`).
#
# Injected ONLY into the admin store index (endpoint_prefix="") by
# `with_admin_store_extras`. The owner umbrella index
# (endpoint_prefix="owner_") must NOT include them — those are
# store-scoped routes an owner viewing the umbrella has no use for.

ADMIN_MONTHLY_PL_REPORT: dict[str, Any] = {
    "key": "monthly_pl",
    "label": "Monthly P&L",
    "description": "Full profit & loss for a single month — income, expenses, and net.",
    "url": "/monthly",
}

ADMIN_LOGS_EXPORTS_CATEGORY: dict[str, Any] = {
    "key":   "logs_exports",
    "label": "Logs & exports",
    "icon":  '<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>',
    "reports": [
        {"key": "audit_log",
         "label": "Audit log",
         "description": "Who changed what, and when — the store's operator audit trail.",
         "url": "/admin/audit-log"},
        {"key": "data_export",
         "label": "Data export",
         "description": "Download CSV / ZIP snapshots of your store's data.",
         "url": "/admin/data-export"},
    ],
}


def with_admin_store_extras(
    registry: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return a shallow copy of the admin report registry with the
    store-only entries injected: Monthly P&L prepended to the
    Financial category, plus a trailing Logs & Exports category.

    Admin store index (``/reports``) only — do NOT call this for the
    owner umbrella index, which must stay free of store-scoped routes.
    Non-mutating: the input registry is left untouched."""
    out: list[dict[str, Any]] = []
    for cat in registry:
        if cat.get("key") == "financial":
            out.append({
                **cat,
                "reports": [ADMIN_MONTHLY_PL_REPORT, *cat["reports"]],
            })
        else:
            out.append(cat)
    out.append(ADMIN_LOGS_EXPORTS_CATEGORY)
    return out


def url_from_endpoint(endpoint: str) -> str | None:
    """Convention-based reverse of the report-route endpoint names.

      ``report_<slug_underscored>``            → ``/reports/<slug>``
      ``owner_report_<slug_underscored>``      → ``/owner/reports/<slug>``

    Returns None for names that don't match the convention so the
    Report Center can flag those as ``coming_soon``.
    """
    if endpoint.startswith("owner_report_"):
        slug = endpoint[len("owner_report_"):].replace("_", "-")
        return f"/owner/reports/{slug}"
    if endpoint.startswith("report_"):
        slug = endpoint[len("report_"):].replace("_", "-")
        return f"/reports/{slug}"
    return None


def resolved_categories(registry: list[dict[str, Any]], endpoint_prefix: str = "") -> list[dict[str, Any]]:
    """Return ``registry`` with each report enriched with a rendered
    URL plus a ``status`` flag the template uses to swap between
    "View" button and "Coming soon" pill.

    URL derivation order:
      1. Literal ``url`` on the registry entry (wins outright).
      2. ``url_from_endpoint(endpoint)`` — convention-based.
      3. None → status='coming_soon'.

    ``endpoint_prefix`` lets the owner Report Center reuse the
    admin registry while routing to owner-prefixed mirrors (every
    ``report_<x>`` admin endpoint maps to ``owner_report_<x>``).
    """
    out = []
    for cat in registry:
        reports = []
        for r in cat["reports"]:
            ep = r.get("endpoint")
            url = r.get("url")  # literal URL takes precedence
            if not url and ep:
                effective_ep = ep
                if endpoint_prefix and not ep.startswith(endpoint_prefix):
                    effective_ep = endpoint_prefix + ep
                url = url_from_endpoint(effective_ep)
            reports.append({
                **r,
                "url": url,
                "status": "ready" if url else "coming_soon",
            })
        out.append({**cat, "reports": reports})
    return out


__all__ = [
    "REPORT_CATEGORIES",
    "STORE_REPORT_CATEGORIES",
    "resolved_categories",
    "url_from_endpoint",
]

"""SQLAlchemy models the Reports module reads from.

The Reports module doesn't own any tables of its own — it
aggregates rows from every other domain. We re-export the
relevant classes here so existing
``from api.Modules.Reports.Models import Transfer`` call sites in
Reports/Services keep working. The canonical definitions live in
their owning domain's ``Models`` package.

Don't add new model definitions here — only re-exports.
"""
from api.Modules.Batches.Models import ACHBatch
from api.Modules.BankSync.Models import BankTransaction
from api.Modules.Customers.Models import Customer
from api.Modules.DailyBook.Models import DailyReport
from api.Modules.ReturnChecks.Models import ReturnCheck
from api.Modules.Tenancy.Models import Store, StoreEmployee, User
from api.Modules.Transfers.Models import Transfer

# Reports-internal constant: transfer statuses that never count as
# volume. Canonical home is ``api.Modules.Transfers.Models``;
# re-exported here under the legacy underscore name so existing
# Reports consumers don't have to change their import.
from api.Modules.Transfers.Models import (
    EXCLUDED_TRANSFER_STATUSES as _EXCLUDED_TRANSFER_STATUSES,
)

__all__ = [
    "ACHBatch",
    "BankTransaction",
    "Customer",
    "DailyReport",
    "ReturnCheck",
    "Store",
    "StoreEmployee",
    "Transfer",
    "User",
    "_EXCLUDED_TRANSFER_STATUSES",
]

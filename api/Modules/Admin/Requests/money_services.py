"""Schemas for Store settings → Money services
(``/admin/money-services``)."""
from pydantic import BaseModel, ConfigDict, Field

from api.Modules.Admin.Requests.store_info import MTCompanyEntry


class MoneyServicesSettings(BaseModel):
    """Everything the money services counter is set up with: the
    company roster (what each one handles, its money order charge),
    the transfer form's countries, the federal remittance tax rate
    and the transfer receipt."""

    model_config = ConfigDict(extra="forbid")

    mt_companies: list[MTCompanyEntry] = []
    transfer_countries: list[str] = []
    # Decimal: 0.01 = 1%. Applies to cash-funded sends only.
    federal_tax_rate: float = 0.01
    # The platform switched the transfer receipt on for this store
    # (``transfer_receipt``); the receipt fields show only then.
    receipt_enabled: bool = False
    receipt_logo_url: str = ""
    receipt_footer: str = ""
    receipt_tax_id: str = ""


class MoneyServicesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: MoneyServicesSettings


class MoneyServicesUpdateRequest(BaseModel):
    """PUT body. Every field optional: a card sends only its own
    fields, so saving the Transfers card never touches the roster.
    None = untouched. Deep validation is the store info service's
    (``update_store_info``), shared with the General tab."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mt_companies: list[MTCompanyEntry] | None = None
    transfer_countries: list[str] | None = Field(None, max_length=100)
    federal_tax_rate: float | None = Field(None, ge=0, le=1)
    receipt_logo_url: str | None = Field(None, max_length=500)
    receipt_footer: str | None = Field(None, max_length=500)
    receipt_tax_id: str | None = Field(None, max_length=40)

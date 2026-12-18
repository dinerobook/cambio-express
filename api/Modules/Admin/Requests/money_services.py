"""Schemas for Store settings → Money services
(``/admin/money-services``)."""
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from api.Modules.Admin.Requests.store_info import MTCompanyEntry


class MsbBankOption(BaseModel):
    """A bank the store can pick for its money services
    (``BankSync.Services.msb_banks``)."""

    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    # What each account to connect is for; its length is how many.
    accounts: list[str]
    # The fee descriptions its built-in bank rules tag as bank charges.
    rules: list[str]


class MsbBankAccountOption(BaseModel):
    """A connected bank account the MSB account can be picked from."""

    model_config = ConfigDict(extra="forbid")

    id: int
    label: str
    last4: str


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
    # Bank for money services. None = no bank picked: the built-in
    # rules every store had before the setting existed.
    msb_bank: str | None = None
    msb_bank_account_id: int | None = None
    # The first bank day the bank's rules apply to since it was last
    # changed (ISO); "" = every day.
    msb_bank_since: str = ""
    banks: list[MsbBankOption] = []
    # How many of the store's bank accounts are connected now.
    bank_accounts_connected: int = 0
    # The connected accounts, listed only for a caller who may see the
    # store's bank (``bank_sync.read``); the MSB account is picked
    # from them.
    bank_accounts: list[MsbBankAccountOption] = []
    bank_accounts_visible: bool = False
    # The fee a new returned check starts with; 0 = none.
    return_check_fee_default: float = 0.0
    # Reconcile accepts an ACH pull off by up to this much in one
    # click, onto the P&L's "ACH differences" line ($5.00 unless set).
    ach_small_difference: float = 5.0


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
    # "" clears the bank (back to no bank picked).
    msb_bank: str | None = Field(None, max_length=40)
    # With a new bank: the first bank day its rules apply to. Left out
    # = today. Ignored when the bank does not change.
    msb_bank_since: date | None = None
    # 0 clears it. Setting one needs ``bank_sync.read``.
    msb_bank_account_id: int | None = Field(None, ge=0)
    # 0 clears it.
    return_check_fee_default: float | None = Field(None, ge=0, le=1000)
    # 0 = always ask.
    ach_small_difference: float | None = Field(None, ge=0, le=1000)

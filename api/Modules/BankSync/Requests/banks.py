"""Schemas for the bank a store's money services run through: the
store's Bank & rules card (``/bank/builtin-rules``) and the
superadmin's bank list (``/superadmin/banks``)."""
from pydantic import BaseModel, ConfigDict, Field


class BuiltinRuleRow(BaseModel):
    """One of the bank's own rules: a bank line containing ``words`` is
    the bank's charge on the account it hit."""

    model_config = ConfigDict(extra="forbid")

    words: str
    # Only on the store's MSB account.
    msb_only: bool = False
    # This store has it on (always true in the superadmin's list).
    on: bool = True


class BuiltinRulesResponse(BaseModel):
    """The store's bank and its rules (Bank & rules)."""

    model_config = ConfigDict(extra="forbid")

    bank_key: str
    bank_name: str
    # False = the store has not picked a bank in Money services; the
    # rules shown are the ones every store had before.
    picked: bool = False
    # The first bank day the rules apply to (ISO); "" = every day.
    since: str = ""
    transfer_words: list[str] = []
    rules: list[BuiltinRuleRow] = []


class BuiltinRuleSwitchRequest(BaseModel):
    """Turn one of the bank's rules on or off for this store."""

    model_config = ConfigDict(extra="forbid")

    words: str = Field(..., min_length=1, max_length=120)
    on: bool


class BankRuleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    words: str = Field(..., min_length=2, max_length=120)
    msb_only: bool = False


class BankCatalogRow(BaseModel):
    """A bank in the superadmin's list."""

    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    accounts: list[str]
    transfer_words: list[str]
    rules: list[BuiltinRuleRow]
    # Comes with the software (Nizari, Another bank): edits replace it,
    # "Reset" brings back the original. A bank added here is deleted.
    built_in: bool = False
    # Edited here (a built-in bank with changes, or an added bank).
    edited: bool = False
    # How many stores picked it.
    stores: int = 0


class BankCatalogListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[BankCatalogRow] = []


class BankCatalogWriteRequest(BaseModel):
    """Add or edit a bank. The key is set on add and never changes."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field("", max_length=40)
    name: str = Field(..., min_length=2, max_length=120)
    accounts: list[str] = Field(..., min_length=1, max_length=4)
    transfer_words: list[str] = Field([], max_length=5)
    rules: list[BankRuleInput] = Field([], max_length=40)


class BankCatalogResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank: BankCatalogRow

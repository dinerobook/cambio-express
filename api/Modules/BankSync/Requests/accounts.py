"""Pydantic schemas for the bank-accounts list endpoint."""
from pydantic import BaseModel, ConfigDict, Field


class BankAccountRow(BaseModel):
    """One connected bank account. Fields mirror what the
    /bank/transactions sidebar + the /bank/connect page render."""

    model_config = ConfigDict(extra="forbid")

    id: int
    institution_name: str = ""
    display_name: str = ""
    nickname: str = ""
    last4: str = ""
    label: str = ""  # nickname → ••last4 → "Account" fallback
    category: str = ""  # checking / savings / credit / other
    subcategory: str = ""
    currency: str = "usd"
    last_balance_cents: int = 0
    last_balance: float = 0.0
    last_balance_as_of: str = ""  # ISO datetime
    enabled: bool = True
    connected_at: str = ""  # ISO datetime
    disconnected_at: str = ""  # ISO datetime, "" if still connected


class BankAccountListResponse(BaseModel):
    """Envelope for /bank/accounts. Order matches the Repository:
    nickname → display_name → institution_name (case-insensitive)
    + id tie-break for stable rendering."""

    model_config = ConfigDict(extra="forbid")

    rows: list[BankAccountRow] = Field(default_factory=list)
    total: int


# ── Stripe Financial Connections connect flow ─────────────


class BankConnectResponse(BaseModel):
    """`POST /api/v2/bank/connect` envelope — minted FC session.

    The SPA hands `clientSecret` to `stripe.collectFinancialConnectionsAccounts()`,
    then POSTs `sessionId` back to `/connect/complete` to trigger
    server-side persistence.  `publishableKey` lets the SPA
    initialise Stripe.js without round-tripping for the env var.
    """

    model_config = ConfigDict(extra="forbid")

    clientSecret: str
    sessionId: str
    publishableKey: str


class BankConnectCompleteRequest(BaseModel):
    """`POST /api/v2/bank/connect/complete` body — the SPA hands
    back the FC session id after Stripe.js resolves so the
    server can fetch + persist the linked accounts."""

    model_config = ConfigDict(extra="forbid")

    sessionId: str


class BankConnectCompleteResponse(BaseModel):
    """Result of persisting an FC session's accounts."""

    model_config = ConfigDict(extra="forbid")

    accounts_added: int
    accounts_total: int


class BankRefreshResponse(BaseModel):
    """Result of a manual balance refresh."""

    model_config = ConfigDict(extra="forbid")

    accounts_refreshed: int
    error: str = ""


class BankSyncTransactionsResponse(BaseModel):
    """Result of a manual transaction sync."""

    model_config = ConfigDict(extra="forbid")

    new_rows: int
    total_seen: int
    error: str = ""


class BankAccountNicknameRequest(BaseModel):
    """Body for `PUT /api/v2/bank/accounts/{id}/nickname`.

    Empty string clears the nickname (label falls back to
    display_name → institution_name + last4).  Server trims +
    truncates to 60 chars to match the legacy column width."""

    model_config = ConfigDict(extra="forbid")

    nickname: str = Field(default="", max_length=60)


class BankBalanceOnDay(BaseModel):
    """One account's balance on the asked day."""

    model_config = ConfigDict(extra="forbid")

    account_id: int
    label: str
    # None = no balance was saved on or before the day: unknown, not $0.
    balance: float | None
    # The day the balance is from: the asked day, or the last one
    # before it that has one.
    balance_date: str | None
    as_of: str | None  # ISO datetime, the bank's own time


class BankBalancesOnDayResponse(BaseModel):
    """`GET /api/v2/bank/balances?day=`"""

    model_config = ConfigDict(extra="forbid")

    day: str
    accounts: list[BankBalanceOnDay]
    # The balances known, added up.
    total: float
    # Every account has a balance of that very day.
    complete: bool

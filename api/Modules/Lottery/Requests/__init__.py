"""Lottery — Request/response schemas.

Money crosses the API as dollars floats (the app-wide contract);
cents stay in the DB + Services (P0-3 convention).
"""
from pydantic import BaseModel, ConfigDict, Field


class GameWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    game_number:      str = Field(..., min_length=1, max_length=20)
    name:             str = Field(..., min_length=1, max_length=120)
    ticket_price:     float = Field(..., gt=0, le=10000)
    tickets_per_pack: int = Field(..., ge=1, le=10000)


class GameUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name:             str | None = Field(None, min_length=1, max_length=120)
    ticket_price:     float | None = Field(None, gt=0, le=10000)
    tickets_per_pack: int | None = Field(None, ge=1, le=10000)


class GameRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    game_number: str
    name: str
    ticket_price: float
    tickets_per_pack: int
    # A pack of the game has a day-close count: price and pack size
    # are fixed from then on (past days are valued with them).
    has_counts: bool


class GameListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    games: list[GameRow]


class GameResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    game: GameRow


class PackActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activated_on:   str = Field(..., min_length=10, max_length=10)
    opening_ticket: int = Field(0, ge=0)
    bin_number:     str = Field("", max_length=10)


class PackReceiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    game_id:     int = Field(..., ge=1)
    pack_number: str = Field(..., min_length=1, max_length=40)
    received_on: str = Field(..., min_length=10, max_length=10)  # YYYY-MM-DD
    # "Put on sale now": receive and activate in one save.
    activate:    PackActivateRequest | None = None


class PackUpdateRequest(BaseModel):
    """Fix a pack's bin or opening ticket (only while it has no count)."""

    model_config = ConfigDict(extra="forbid")

    bin_number:     str | None = Field(None, max_length=10)
    opening_ticket: int | None = Field(None, ge=0)


class PackDateRequest(BaseModel):
    """Settle / return — just the effective date."""

    model_config = ConfigDict(extra="forbid")

    on: str = Field(..., min_length=10, max_length=10)


class PackReturnRequest(PackDateRequest):
    """A pack that was on sale goes back with its last count: the next
    ticket to sell. Not needed for one never put on sale, or already
    counted that day."""

    next_ticket: int | None = Field(None, ge=0, le=10000)


class PackRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    game_id: int
    game_number: str
    game_name: str
    ticket_price: float
    tickets_per_pack: int
    pack_number: str
    status: str
    bin_number: str
    received_on: str | None
    activated_on: str | None
    settled_on: str | None
    opening_ticket: int
    # The pack has a day-close count: its opening ticket and bin are
    # fixed from then on.
    counted: bool


class PackListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packs: list[PackRow]


class PackResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack: PackRow


class DayCountWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack_id:        int = Field(..., ge=1)
    closing_ticket: int = Field(..., ge=0)


class DayCountRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack_id: int
    pack_number: str
    bin_number: str
    game_number: str
    game_name: str
    ticket_price: float
    counted: bool
    # Still on sale. A closed or deleted pack keeps the days it sold on,
    # and takes no new count.
    open: bool
    closing_ticket: int | None
    previous_reference: int
    sold: int
    value: float


class DaySummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str
    rows: list[DayCountRow]
    total_sold: int
    total_value: float
    uncounted_active_packs: int


# ── The day sheet (owner, 2026-12-15) ─────────────────────────

_CENTS = 10_000_000_000


class LotterySheetWriteRequest(BaseModel):
    """The lottery terminal's receipt for one day, in cents.
    Send only what changed: a figure left out stays as it is.
    `settlements_register` null = take the register's scratch-off
    sales; a number = what the store typed in its place."""
    model_config = ConfigDict(extra="forbid")

    online_sales: int | None = Field(None, ge=0, le=_CENTS)
    net_cashes: int | None = Field(None, ge=0, le=_CENTS)
    inst_cashes: int | None = Field(None, ge=0, le=_CENTS)
    settlements: int | None = Field(None, ge=0, le=_CENTS)
    adjustments: int | None = Field(None, ge=-_CENTS, le=_CENTS)
    commissions: int | None = Field(None, ge=0, le=_CENTS)
    settlements_register: int | None = Field(None, ge=0, le=_CENTS)


class LotterySheetRow(BaseModel):
    """One comparison: the receipt's figure against the register's.
    `key` is a receipt field, or "payouts" when the store rings both
    kinds of prize under one department. `register_cents` and
    `over_short_cents` are null when the register said nothing for the
    day; `own_cents` is the register's own figure whatever is typed."""
    model_config = ConfigDict(extra="forbid")

    key: str
    receipt_cents: int
    register_cents: int | None
    over_short_cents: int | None
    typed: bool
    own_cents: int | None


class LotterySheetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str
    saved: bool
    values: dict[str, int]
    settlements_register: int | None
    rows: list[LotterySheetRow]
    # What the receipt says the store owes the lottery.
    balance_cents: int
    # The rows added up; joins the Daily book's over / short. Null until
    # the day's receipt is typed, or with nothing to compare it with.
    over_short_cents: int | None
    # The day's Daily book is locked: the receipt cannot change.
    is_locked: bool
    updated_at: str | None

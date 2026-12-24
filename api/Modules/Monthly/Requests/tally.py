"""Schemas for the month-end tally
(`GET /monthly/{year}/{month}/tally`, Services/tally.py)."""
from datetime import date

from pydantic import BaseModel, ConfigDict


class TallyPlace(BaseModel):
    """Where money sits, on the evening before the month and on the
    tally's last day. Negative = it belongs to others."""

    model_config = ConfigDict(extra="forbid")

    key: str
    opening: float
    closing: float


class TallyReason(BaseModel):
    """Money that is on one side only. Positive = the business holds
    more than the P&L says."""

    model_config = ConfigDict(extra="forbid")

    key: str
    amount: float
    day: date | None
    text: str
    transaction_id: int | None


class TallyUnknown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    text: str


class TallyResponse(BaseModel):
    """`tallies` is null while a figure is missing (`unknown` says
    which) or before the first tally (`started` false)."""

    model_config = ConfigDict(extra="forbid")

    started: bool
    opening_day: date
    as_of: date | None
    final: bool
    tallies: bool | None
    places: list[TallyPlace]
    opening: float
    closing: float
    net_profit: float
    taken_out: float
    gap: float
    reasons: list[TallyReason]
    unexplained: float
    unknown: list[TallyUnknown]
    slow: list[TallyReason]

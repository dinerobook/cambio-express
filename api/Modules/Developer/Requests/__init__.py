"""Developer — request and response schemas."""
from pydantic import BaseModel, ConfigDict, Field


class DevFileRow(BaseModel):
    id: int
    filename: str
    # "journal" (a register event), "movement" (a period report),
    # "pdf" (a day report as a PDF: kept, never read) or "unknown" (a
    # file nothing could read).
    kind: str
    # The event the file holds (sale, refund, void, other,
    # financial), "movement", or "" when it could not be read.
    event_kind: str
    business_date: str | None
    received_at: str | None
    imported: bool
    # Why it did not import ("" when it did, and for a PDF).
    reason: str
    # Read but for some of its events: what was read counts.
    partly: bool
    # P11 — the file brought a transaction already staged from another
    # file (same register, transaction number and event start):
    # "different" (other content), "same" (sent before), "" (no).
    # Never counted; the first copy is the one booked.
    repeat: str
    # That first file (null when it is gone).
    repeat_of_id: int | None
    repeat_of_file: str


class DevFileSummary(BaseModel):
    """The store's files as a whole, whatever the filters."""

    files: int
    not_imported: int
    # Files whose transaction was already staged from another file,
    # with other content (P11).
    different_content: int
    last_received_at: str | None


class DevFileListResponse(BaseModel):
    rows: list[DevFileRow]
    total: int
    page: int
    total_pages: int
    summary: DevFileSummary
    store_id: int
    store_name: str


class DevRelatedFile(BaseModel):
    """Another file holding the same transaction (P11)."""

    # Null when that file is gone (deleted on this tab).
    id: int | None
    filename: str
    # "first" — the copy that counts, this file repeats it; "repeat" —
    # a later file repeating this one's transaction.
    role: str
    differs: bool


class DevFileDetailResponse(BaseModel):
    file: DevFileRow
    same_transaction: list[DevRelatedFile]
    store_id: int
    store_name: str
    size_bytes: int
    # The file's text as Passport wrote it (decoded with the
    # encoding its XML declaration names), cut at
    # ``SHOW_LIMIT_BYTES`` — the raw route always has all of it.
    xml: str
    encoding: str
    truncated: bool
    line_count: int


# ── BOInBox: what a back office wrote for Passport ─────────


class DevBoInBoxRow(BaseModel):
    id: int
    filename: str
    # "item", "fuel_price", "report_request" or "other".
    kind: str
    # The name of the file's first element ("" when it is not XML).
    document: str
    size_bytes: int
    received_at: str | None


class DevBoInBoxSummary(BaseModel):
    """The store's BOInBox files as a whole, whatever the filters."""

    files: int
    item: int
    fuel_price: int
    report_request: int
    last_received_at: str | None


class DevBoInBoxListResponse(BaseModel):
    rows: list[DevBoInBoxRow]
    total: int
    page: int
    total_pages: int
    summary: DevBoInBoxSummary
    store_id: int
    store_name: str


class DevBoInBoxDetailResponse(BaseModel):
    file: DevBoInBoxRow
    store_id: int
    store_name: str
    size_bytes: int
    # As ``DevFileDetailResponse``: cut at ``SHOW_LIMIT_BYTES``.
    xml: str
    encoding: str
    truncated: bool
    line_count: int


# ── Deleting files by date range ───────────────────────────


class DevDeletePreviewResponse(BaseModel):
    """What a delete would remove, and the days it may not touch."""

    # True when this login may delete (a superadmin signed in as the
    # store; a staff login's Developer tab is read only).
    can_delete: bool
    # The store's open day: it and every later day cannot be picked.
    open_day: str
    # Business days before the open day with register files that are not
    # booked yet: they cannot be picked either.
    unbooked_dates: list[str]
    # The range asked about ("" when none was), what it holds by kind,
    # and its locked days (the open day stands for every later day).
    start: str
    end: str
    journal: int
    reports: int
    failed: int
    total: int
    blocked_dates: list[str]


class DevDeleteFilesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str = Field(..., min_length=10, max_length=10)  # YYYY-MM-DD
    end: str = Field(..., min_length=10, max_length=10)


class DevDeleteFilesResponse(BaseModel):
    start: str
    end: str
    deleted: int
    journal: int
    reports: int
    failed: int

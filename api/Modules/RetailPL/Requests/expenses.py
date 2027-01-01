"""RetailPL — request and response shapes of the Daily book's Expenses
tab and of the store's expense categories. Money is integer cents."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from api.Modules.RetailPL.Services.expense_categories import MAX_NAME

Section = Literal["expense", "income"]
PaidBy = Literal["check", "bank", "card", "cash"]
BuiltIn = Literal["goods", "fuel", "lottery", "bank_charges"]


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── The tab ────────────────────────────────────────────────────


class ExpenseOption(_Shape):
    slug: str
    # Empty for a built-in kind: the page names it in the person's
    # language.
    name: str
    section: Section


class ExpenseRow(_Shape):
    id: int
    day: str
    section: Section
    slug: str
    # Empty for a built-in kind. A name deleted since is still here.
    name: str
    amount_cents: int
    # None: typed before anybody was asked.
    paid_by: PaidBy | None
    note: str
    # Sent back with a change, to say which version it was made on.
    version: str


class ExpensesResponse(_Shape):
    rows: list[ExpenseRow]
    options: list[ExpenseOption]


class ExpenseRequest(_Shape):
    section: Section
    day: dt.date
    # What it was for: one of the options. Empty beside a new name.
    slug: str = Field(default="", max_length=60)
    # A name the store does not have yet: saving makes it.
    new_name: str = Field(default="", max_length=MAX_NAME)
    amount_cents: int
    # Only one typed before the question was asked may leave it out.
    paid_by: PaidBy | None = None
    note: str = Field(default="", max_length=200)


class ExpenseChangeRequest(ExpenseRequest):
    # The row's ``version`` when the popup opened.
    version: str = Field(max_length=40)


# ── The names ──────────────────────────────────────────────────


class ExpenseCategoryRow(_Shape):
    id: int
    slug: str
    name: str
    section: Section
    # Typed amounts and bank rows on it.
    used: int


class ExpenseBuiltInRow(_Shape):
    slug: BuiltIn
    section: Section


class ExpenseCategorySaved(_Shape):
    """``name``: as it was written down, every word with a capital."""
    ok: bool
    name: str


class ExpenseCategoriesResponse(_Shape):
    rows: list[ExpenseCategoryRow]
    built_in: list[ExpenseBuiltInRow]


class ExpenseCategoryCreate(_Shape):
    name: str = Field(max_length=200)
    section: Section


class ExpenseCategoryRename(_Shape):
    name: str = Field(max_length=200)


class StartingCategoryRow(_Shape):
    name: str
    section: Section
    # The store has it already.
    have: bool


class StartingCategoriesResponse(_Shape):
    rows: list[StartingCategoryRow]


class StartingCategoriesRequest(_Shape):
    names: list[str] = Field(max_length=200)


class StartingCategoriesAdded(_Shape):
    added: int


__all__ = [
    "BuiltIn", "ExpenseBuiltInRow", "ExpenseCategoriesResponse",
    "ExpenseCategoryCreate", "ExpenseCategoryRename", "ExpenseCategoryRow",
    "ExpenseChangeRequest", "ExpenseOption", "ExpenseRequest", "ExpenseRow",
    "ExpensesResponse", "PaidBy", "Section", "StartingCategoriesAdded",
    "StartingCategoriesRequest", "StartingCategoriesResponse",
    "StartingCategoryRow",
]

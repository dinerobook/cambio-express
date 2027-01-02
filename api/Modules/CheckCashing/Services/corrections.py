"""Check cashing — correcting and deleting records.

Mistakes happen, so whoever holds the box (the store's Admin by
default) may change or delete anything here, and a delete is permanent
(owner, 2026-12-30). What holds for every one of them:

* a check belongs to the store that cashed it: only that store
  corrects or deletes it;
* the customer's CTR follows (``ctr.sync``). Once it is FILED, the
  check's money and customer are locked for the five years the law
  wants the report kept (31 CFR 1010.306(a)(2), 1010.430);
* money the customer brought back is never dropped by itself: the
  payments of a bad check are removed first;
* a customer or a company with checks stays: its checks point at it.

The controllers write the audit row, which outlives the record. Rules:
this module's ``INVARIANTS.md`` ("Correct and delete").
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from api.Modules.CheckCashing.Models import (
    CashedCheck, CheckCompany, CheckCustomer, CheckPicture, CtrReport,
)
from api.Modules.CheckCashing.Services import (
    CheckCashingConflictError, get_company, get_customer,
)
from api.Modules.CheckCashing.Services import bad_checks, ctr, ofac
from api.Modules.CheckCashing.Services.cashing import get_check


@dataclass
class CheckEdit:
    customer_id: int
    company_id: int
    check_number: str
    check_date: date | None
    amount_cents: int
    fee_cents: int


def _refuse_filed(
    db: Session, check: CashedCheck, customer_id: int, today: date,
) -> None:
    filed = ctr.kept_report(
        db, customer_id, today, store_id=int(check.store_id),
        day=check.store_day,
    )
    if filed is not None:
        raise CheckCashingConflictError(
            "This check is part of a CTR filed with FinCEN on "
            f"{filed.filed_on:%b %d, %Y}. The law wants it kept for "
            f"{ctr.FILED_KEEP_YEARS} years, so its customer and money "
            "cannot change and it cannot be deleted.",
        )


def update_check(
    db: Session, store_id: int, store_ids: list[int], check_id: int,
    edit: CheckEdit, *, today: date,
) -> tuple[CashedCheck, list[str]]:
    """Correct a check. Returns it with what changed, in words."""
    row = get_check(db, [store_id], check_id)
    customer = get_customer(db, store_ids, edit.customer_id)
    company = get_company(db, store_ids, edit.company_id)
    fee = edit.fee_cents if row.status != "declined" else 0
    if fee > edit.amount_cents:
        raise CheckCashingConflictError("The fee cannot be more than the check.")
    cash = edit.amount_cents - fee if row.status != "declined" else 0
    old_customer = int(row.customer_id)
    if row.status == "cashed" and (
        old_customer != customer.id or row.cash_cents != cash
        or row.amount_cents != edit.amount_cents
    ):
        for customer_id in {old_customer, int(customer.id)}:
            _refuse_filed(db, row, customer_id, today)

    def money(cents: int) -> str:
        return f"${cents / 100:,.2f}"

    number = edit.check_number.strip()
    pairs = [
        ("customer", row.customer.full_name, customer.full_name,
         old_customer != customer.id),
        ("company", row.company.name, company.name, row.company_id != company.id),
        ("number", row.check_number or "none", number or "none",
         (row.check_number or "") != number),
        ("date", str(row.check_date or "none"), str(edit.check_date or "none"),
         row.check_date != edit.check_date),
        ("amount", money(row.amount_cents), money(edit.amount_cents),
         row.amount_cents != edit.amount_cents),
        ("fee", money(row.fee_cents), money(fee), row.fee_cents != fee),
    ]
    changed = [f"{name} {old} → {new}" for name, old, new, diff in pairs if diff]
    if not changed:
        return row, changed
    bad = bad_checks.bad_checks_for(db, [int(row.id)]).get(int(row.id))
    if bad is not None:
        bad_checks.set_owed(bad, edit.amount_cents, int(bad.fee_cents or 0))
    if old_customer != customer.id or row.company_id != company.id:
        # These names were not the ones compared with the OFAC list.
        row.ofac_list_at = None
    row.customer, row.company = customer, company
    row.check_number, row.check_date = number, edit.check_date
    row.amount_cents, row.fee_cents, row.cash_cents = edit.amount_cents, fee, cash
    db.flush()
    for customer_id in {old_customer, int(customer.id)}:
        ctr.sync(db, store_id, customer_id, row.store_day)
    return row, changed


def delete_check(
    db: Session, store_id: int, check_id: int, *, today: date,
) -> None:
    """Remove a check for good, with its pictures and its bad check."""
    row = get_check(db, [store_id], check_id)
    customer_id, day = int(row.customer_id), row.store_day
    if row.status == "cashed":
        _refuse_filed(db, row, customer_id, today)
    bad = bad_checks.bad_checks_for(db, [int(row.id)]).get(int(row.id))
    if bad is not None:
        bad_checks.remove(db, bad)
    db.query(CheckPicture).filter_by(cashed_check_id=row.id).delete(
        synchronize_session=False,
    )
    db.delete(row)
    db.flush()
    ctr.sync(db, store_id, customer_id, day)


def _refuse_with_checks(count: int, what: str) -> None:
    if count:
        raise CheckCashingConflictError(
            f"This {what} has {count} check{'' if count == 1 else 's'}. "
            f"Delete or move {'it' if count == 1 else 'them'} first.",
        )


def delete_customer(
    db: Session, store_ids: list[int], customer_id: int, *, today: date,
) -> CheckCustomer:
    """Remove a customer nobody has a check for, with their IDs,
    pictures and the CTRs that came to nothing."""
    row = get_customer(db, store_ids, customer_id)
    _refuse_with_checks(
        db.query(CashedCheck).filter_by(customer_id=row.id).count(), "customer",
    )
    if ctr.kept_report(db, int(row.id), today) is not None:
        raise CheckCashingConflictError(
            "This customer is on a CTR filed with FinCEN, which the law "
            f"wants kept for {ctr.FILED_KEEP_YEARS} years.",
        )
    ofac.drop_decisions(db, row)
    for model in (CtrReport, CheckPicture):
        db.query(model).filter_by(customer_id=row.id).delete(
            synchronize_session=False,
        )
    db.delete(row)
    db.flush()
    return row


def delete_company(
    db: Session, store_ids: list[int], company_id: int,
) -> CheckCompany:
    row = get_company(db, store_ids, company_id)
    _refuse_with_checks(
        db.query(CashedCheck).filter_by(company_id=row.id).count(), "company",
    )
    ofac.drop_decisions(db, row)
    db.delete(row)
    db.flush()
    return row

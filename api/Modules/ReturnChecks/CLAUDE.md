# ReturnChecks — returned customer checks (back office)

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/ReturnChecks.tsx` and its siblings
> (`ReturnCheckForm`, `ReturnCheckBatches`, `ReturnCheckBatch`,
> `ReturnCheckBatchForm`, `ReturnCheckParties`).

## Money rules (unchanged by batches)
- A check is `pending` until paybacks reach face + fee (auto
  `recovered`) or a person marks it `loss` / `fraud`. Only the status
  date (`status_changed_on`) moves money into a month's P&L; the
  returned date (`bounced_on`) never does.
- Every payback is a `ReturnCheckPayment`. **Only cash moves the
  drawer** (owner, 2026-12-23): a cash (or blank) one is mirrored by a
  `DailyLineItem(kind='return_payback')` on its day, and a locked day
  refuses it (`_refuse_locked_day`). A wire, Zelle, cashier's check or
  any other method goes to the bank: `on_daily_book = False`, no daily
  book line, no lock. NULL = recorded before the rule, its line stays.
  When that money reaches the bank its row is tagged "Returned check
  paid back" (`returned_check_paid`, never income). Paybacks go
  through "Record return" only.
- Mark loss / fraud takes the day it counts (`on`, default today;
  never the future nor before the check came back).
- The fee lives on the check only. The daily book's "Return check hold
  fees" box is retired: it shows only on a day (or a P&L month) that
  already has an amount.
- **The bank row that took a check back is the same money**
  (`bank_transaction_id`): BankSync INVARIANTS "Returned checks". Add,
  edit, delete keep the link right (`_bank_side_changed`).
- Every SPA save calls `useRefreshReturnChecks()`: the lists, the
  Monthly P&L, the bank and the dashboard are read again.

## Default fee
- A new returned check (Add popup, each check of a new batch) starts
  with the store's default fee, Store settings → Money services
  (`Store.return_check_fee_default`, NULL = $0 as before), read from
  `GET /return-checks/defaults` (`return_checks.create`). Only a
  starting value: the person can change it, the server never fills
  it in, and a saved check keeps the fee it was saved with.
- Returned checks are on for every store since 2026-12-16 (owner:
  "a required feature"; `module_check_cashing` is in
  `PERMANENT_FLAG_KEYS`, no switch). The box reads the module
  (`module_check_cashing`, `RETURNED_CHECKS_MODULE` in
  `frontend/src/lib/storeModules.ts`); without it the page's save
  sends no fee, so a stored default is kept for when it comes back.

## Batches (`msb_return_check_batch`)
- A batch is the checks the bank sent back together (one return
  notice): `returned_on`, the bank `reference`, notes. It holds no
  money; its totals come from its checks (`Services/batches.py`
  `batch_totals`).
- A check in a batch is dated by the batch: `bounced_on` follows
  `returned_on` on create, on move into a batch, and when the batch's
  date is edited. Nothing else changes when a batch changes.
- A batch with checks is never deleted; only an empty one, with a
  confirm in the SPA.
- `batch_id`, `routing_number`, `account_number` on the write body are
  applied **only when sent** (`UNSET` in `Services/__init__.py`), so a
  page that predates batches cannot clear them.

## Deleting a check (entered by mistake)
- `DELETE /return-checks/{id}` (`delete_return_check`) needs
  `return_checks.delete` — Admins by default, employees only when
  granted. It is audited with a snapshot of the check.
- Refused (409) while the check has any payback or `return_payback`
  daily-book line: the person removes those first, each through its
  own locked-day check, so deleting never edits the daily book or a
  locked day. A deleted loss / fraud check leaves that month's P&L.
- The SPA offers it on the check's page only when it has no payments
  (else a hint says to remove them first). A $0 amount is refused
  (422) on purpose: delete is the way to remove a wrong entry.

## Tracking by company / customer
- `parties.py` `party_key` is the ONE rule that two typed names are the
  same party (case, accents, punctuation, spaces ignored; nothing
  fuzzy). The By company / By customer lists (`Services/tracking.py`),
  the list's `?company=` / `?customer=` filters and the form's name
  suggestions all use it, so a tracking row opens exactly the checks
  it counted. Worked out live; nothing is stored.

## Link to check cashing (planned, NOT wired)
The check cashing app (`api/Modules/CheckCashing/`, flag `check_desk`)
stays standalone until the owner switches the link on. The intended
shape, so the data model already fits:
1. When a manager marks a cashed check bad (`BadCheck`, reason `nsf` /
   closed / stop / fraud), the CheckCashing service calls ONE function
   here (e.g. `create_from_bad_check`) inside the same transaction.
2. It creates a `ReturnCheck` with: customer = `CheckCustomer.full_name`,
   company = `CheckCompany.name`, `routing_number` / `account_number`
   from the company, check number, amount, the bad check's fee as
   `return_check_fee`, `bounced_on` = `BadCheck.returned_on`, and puts
   it in that day's batch (find-or-create by store + date).
3. A new nullable `bad_check_id` column (unique) links the two so the
   same bad check never creates two returned checks, and paybacks are
   recorded once (which side owns paybacks is the owner's call then).

# Check cashing — invariants

## Opt-in and standalone

- Every route answers **403 "Check cashing is not turned on for this
  store."** until the store's `check_desk` flag is on. The flag is
  declared OFF in `DEFAULT_FEATURE_FLAGS` and resolved with
  `opt_in_flag_enabled` (never fails open). It reaches the SPA through
  `features` on `/auth/session-status` (`OPT_IN_NAV_FLAG_KEYS` in
  `api/Modules/Billing/Services/feature_flags.py`).
- Nothing outside this module reads these tables (the one exception:
  the bell's read-only "CTR due", see "CTR"), and this module writes
  nothing outside them except operator-audit rows.

## Rights

| Right | Who by default | Allows |
|---|---|---|
| `check_cashing.read` | Admin, employee | Customers, companies, their profiles with the latest checks, one bad check, settings (read) |
| `check_cashing.create` | Admin, employee | Add a customer or company; cash a check or save it as not accepted; record a bad check payment |
| `check_cashing.update` | Admin, employee | Edit a profile, add / edit / remove an ID |
| `check_cashing.delete` | Admin | Delete a customer or company for good |
| `check_cashing_checks.read` | Admin, employee | The lists of every check and bad check, and the report |
| `check_cashing_checks.update` | Admin | Correct a check or a bad check; undo a write-off |
| `check_cashing_checks.delete` | Admin | Delete a check, a bad check or one of its payments for good |
| `check_cashing_manage.update` | Admin | Settings; CTRs and the whole SSN; block or trust; an own fee on a customer or company; approve a check that needs a manager; answer a name on the OFAC list; void a check; mark a bad check; write one off |

- **The Admin may correct or delete anything, and a delete is
  permanent; everyone else gets only the boxes the Admin ticks**
  (owner, 2026-12-30). The one thing that stays is what the law keeps
  (see "Correct and delete").
- All three resources are in `LATER_RESOURCES` so existing databases
  get their defaults once. `check_cashing_checks` was split off on
  2026-12-30: a role that held any `check_cashing` box got its View
  once (`split_resources.py`), so nobody lost a list.
- The manage switch is checked only when a value it owns **changes**:
  a cashier saving a blocked customer's new phone number, status and fee
  untouched, needs no manage right.
- The view-only Accountant is refused (not on its route list).

## Data

- Money is integer cents. A fee is `fee_kind` + `fee_value`: `percent`
  stores basis points (1% = 100), `flat` stores cents; NULL kind = no
  own fee. The API speaks percent and dollars (value × 100 stored).
- Fee order (`work_out_fee`): the customer's own fee, else the
  company's, else the store default from settings; then the optional
  base charge (checks under `base_charge_under` pay at least
  `base_charge`); never more than the check. A percent rounds half up
  to the cent. Settings without a saved row read `DEFAULT_SETTINGS`.
- A customer is created with at least one ID (max 10) and can never
  remove the last one (409): no check is cashed without an ID on file
  (owner, 2026-11-07). An expired ID only warns by default;
  `expired_id_mode = "block"` makes it block (enforced from PR 2).
- A company's routing number passes the ABA check digit
  (`aba_routing_valid`); routing + account are entered together or not
  at all, and are unique within the owner umbrella (409 naming the
  company that holds them).
- Status is `normal` / `trusted` / `blocked`; going back to `normal`
  clears the reason.

## Scope

- Customers and companies are pinned to the store that added them and
  shared across its owner umbrella (`sibling_store_ids`), like the
  Transfers customer list. Every read and write checks the row's store
  is in the caller's umbrella (404 otherwise). Each sibling store still
  needs its own `check_desk` switch.
- Every table is in the retention purge (`STORE_OWNED_MODELS`): cashed
  checks first, then customer IDs, customers, companies. Before a
  store is purged, a customer or company it added that a sibling store
  cashed checks for moves to that store, IDs and all
  (`rehome_shared_parties`), and pointers at the doomed store's logins
  on a sibling's checks are cleared, so a sibling's records survive.

## Cash a check

One `msb_cashed_check` row per check brought to the counter, status
`cashed`, `declined` (not accepted, with a reason) or `voided`.
`Services/cashing.py` is the only writer.

- **The review** (`review()`) is worked out live from what is typed
  and never saved by itself (`POST /checks/review` changes nothing).
  Each item has a level:

  | Level | Meaning | Codes |
  |---|---|---|
  | `block` | cannot be cashed until fixed | `customer_blocked`, `company_blocked`, `no_id`, `id_expired` when `expired_id_mode = "block"`, `ctr_details` (a CTR is due and the customer's CTR details are missing; `fields` names them), `customer_ofac_review` / `company_ofac_review` (a name like one on the OFAC list nobody has answered; `hits` are the entries), `customer_ofac_match` / `company_ofac_match` (a manager said it is the one on the list); see "OFAC" |
  | `approve` | a manager (`check_cashing_manage.update`) ticks it | `duplicate` (same company + check number already cashed in the umbrella), `daily_limit` (today's cashed total + this check over the store's `daily_limit_cents`), `customer_bad_check` / `company_bad_check` (an open bad check of this customer / company in the umbrella; count and amount still owed) |
  | `warn` | the cashier ticks that they checked it | `cashed_today`, `id_expired` (default mode, every ID expired), `future_dated`, `stale_dated` (over 180 days), `ofac_unchecked` (no list yet), `ofac_old_list` |
  | `info` | shown only | `customer_trusted`, `company_trusted`, `first_check`, `ctr_due` (the day's cash with this check over $10,000), `gto_due` (from $1,000 with the border order on); see "CTR" |

  The SPA lists them worst first. "Today" is the store's day
  (`store_local_today`); totals count `cashed` checks across the owner
  umbrella, so a customer cannot split a limit across sibling stores.
- **Cashing** (`record()`) runs the review again on the server and
  refuses (409) while any block is left or any `warn`/`approve` code is
  not in `acknowledged`; an `approve` code from someone without the
  manage right is 403. The fee charged may differ from the suggested
  one (both are saved, the audit summary shows both) but never exceeds
  the check. `cash_cents = amount − fee`. The ticked codes are saved
  in `warnings`, the approving manager in `approved_by`.
- **Not accepted** is always saved, with its reason, even for a
  blocked customer: it is the history the next cashier sees.
- **Void**: manager only, at the store that cashed it, on the same
  store day (later it is a bad check, below); with a reason. A bad
  check is never voided. A voided
  or declined check never counts towards today's total or the stats.
- **Stats** on a profile: this store, plus "all your stores" when the
  umbrella has more than one; the latest 15 checks of every status. A
  cross-DineroBook network count needs the owner's go-ahead first.

## Correct and delete

`Services/corrections.py` (checks, customers, companies) and
`Services/bad_checks.py`; routes in `Controllers/corrections.py`.

- **A check** (`PUT` / `DELETE /checks/{id}`): any status, any day,
  only at the store that cashed it (a linked store looks). Customer,
  company, number, check date, amount and fee; the cash is worked out
  again and today's review is not run. Deleting takes its pictures and
  its bad check along. The void (same day, with a reason) stays for
  whoever has no delete.
- **A bad check** (`PUT` / `DELETE /bad-checks/{id}`): what the marking
  asked is corrected, or the marking is deleted and the check stays
  `cashed`. What is owed follows the check's amount and the fee, never
  below what was paid back, and the status follows it. A write-off is
  undone (`undo-write-off`); a payment typed wrong is removed by the
  store that took it or the one that cashed the check.
- **Money paid back is never dropped by itself**: a bad check with
  payments, or its check, is deleted only after the payments (409), the
  same rule as Returned checks.
- **A customer or company with checks** cannot be deleted (409 with the
  count): delete or move the checks first, or block them.
- **A filed CTR stays** for five years (31 CFR 1010.306(a)(2),
  1010.430; `FILED_KEEP_YEARS`): its checks keep their customer and
  money and are not deleted, no check moves onto that customer's day,
  and the customer stays (409 naming the filing). Number, check date
  and company are still corrected. A report not filed yet just follows
  (`ctr.sync`). This has no override: the store would be breaking the
  law, not fixing a mistake.
- **A customer or company a manager said IS on the OFAC list stays**
  (409): that record is kept. Other answers go with the party.
- **Every one is audited with what it was** (old → new, or the facts of
  what was deleted): the audit row is all that is left.
- The SPA shows Edit and Delete from `can_edit` / `can_delete` on the
  row (the box and the store); a refusal shows in the popup.

## Bad checks

A cashed check the bank sent back. One `msb_bad_check` row per cashed
check (unique), its paybacks in `msb_bad_check_payment`.
`Services/bad_checks.py` is the only writer.

- **Marking** (`POST /checks/{id}/bad-check`): manager only, at the
  store that cashed it, only a `cashed` check, once (409); reason
  `nsf` / `closed_account` / `stop_payment` / `fraud` / `other`; the
  return date between the day it was cashed and today; an optional
  returned-check fee. The customer owes the check's amount plus that
  fee (`owed_cents`). The check itself stays `cashed`: it was cashed,
  and the day's totals do not change after the fact.
- **Payments** (`POST /bad-checks/{id}/payments`, `check_cashing.create`):
  at any store of the owner umbrella (the payment keeps the store that
  took it), dated the store's today, never more than what is left
  (409). At zero the bad check is `paid` and closes.
- **Write off** (`POST /bad-checks/{id}/write-off`): manager only, with
  a reason; what is left is a loss and the bad check closes as
  `written_off`. A closed bad check takes nothing more (409).
- **While open** it raises `customer_bad_check` and `company_bad_check`
  (approve) on Cash a check, across the umbrella.
- **The list** (`GET /bad-checks`): every store of the umbrella,
  status filter, live search on customer, company or check number, plus
  the umbrella's open count and amount still owed. The page opens on
  Open.
- **Standalone**: nothing here reaches the daily book, the P&L or the
  back office Returned checks; booking a loss there is the owner's later
  call.
- **Purge**: paybacks, then bad checks, before cashed checks. Before
  that, every payback touching the store moves onto its bad check's
  store (one the store took for a sibling's bad check stays with the
  sibling), and pointers at the store's logins on a sibling's bad
  checks and paybacks are cleared (`rehome_bad_checks`).

## CTR

A Currency Transaction Report is due to FinCEN when cash paid to one
person in one business day goes over $10,000 (31 CFR 1022.311). One
`msb_check_ctr` row per customer, store day and EIN;
`Services/ctr.py` is the only writer. Plan the owner approved on
2026-11-15: https://claude.ai/artifact/TXgHwm7Kx5AKPcEniJzoKE
(option 1: DineroBook prepares, the store files on BSA E-Filing and
saves the BSA ID back; direct filing later).

- **Cash** is the sum of `cash_cents` (amount − fee) of the
  customer's `cashed` checks on the store day, across the umbrella
  stores with the **same EIN** (one business, aggregated; a sibling
  store under another EIN files its own). A store with no EIN yet
  counts alone.
- **Over the line**: `ctr` when cash > $10,000 (due 15 days after the
  day); with the store's `gto_enabled` switch (Southwest Border
  Geographic Targeting Order, off by default) `gto` from $1,000, due
  in 30 days, with the mark `MSB0926GTO` for field 45 (Part IV) of the form (GTO reissued 2026-09-02, to 2027-03-01).
- **At the counter** (`review()`): with this check over the line,
  `ctr_due` / `gto_due` (info) and, while any of the customer's CTR
  details (date of birth, SSN / ITIN, occupation, street, city, state,
  ZIP) is missing, `ctr_details` (block). The cashier fills them in a
  popup without leaving the check. Not accepted is still saved.
- **The report** follows the checks (`sync()` after every cash and
  void): created at `to_file` when the day goes over, back to
  `not_needed` if a void takes it under, never touched once `filed`.
- **Filing** (`POST /ctrs/{id}/file`, manager): the 14-digit BSA ID
  from FinCEN's acknowledgement and the filed date (between the day
  and today); only a `to_file` report; then it locks. A BSA ID or date
  typed wrong is corrected (`PUT /ctrs/{id}/filing`, manager); a filed
  report never goes back to `to_file`.
- **The SSN / ITIN** is encrypted at rest (Fernet,
  `Services/pii.py`, key `CHECK_PII_KEY`, else `SECRET_KEY`); only the
  last four show (`•••-••-1234`). The whole number shows only to a
  manager through `POST /customers/{id}/reveal-tin`, audited every
  time. It is never in a log, an audit summary, a CSV or the list.
  A new number replaces the old; an empty box keeps it.
- **The Compliance page** (`/check-cashing/compliance`, a desk page,
  manager only): To file (default) / Filed / All, soonest due first,
  the to-file, due-in-5-days and overdue counts; a report opens with
  the filer (store settings: legal name, EIN, address, contact, MSB
  registration), the person, the checks, and Mark filed.
- **The bell**: "CTR due" (`check_cashing.ctr_due`,
  `check_cashing_manage.update`) once a report to file is due within 5
  days, overdue after. The one place outside this module that reads
  its tables (read only, owner's plan approval 2026-11-15).
- **Purge**: CTR reports with the store, before cashed checks.

## OFAC

The Treasury's list of sanctioned people and organizations (SDN). Off
until the Admin turns it on (`ofac_enabled` on the settings; a page
that does not send it keeps it). Off changes nothing at all.

- **One copy of the list for every store** (`msb_ofac_list`,
  `msb_ofac_entry`; about 18,000 names, 7 MB; ships and planes left
  out), written only by `Services/ofac_list.py`. It refreshes itself:
  a review, opening the Windows app or switching the check on starts a
  download behind the answer when the last one is over 6 hours old, one
  at a time, 15 minutes apart after a failure. Nobody waits for it and
  no scheduled job is needed.
- **Whole or not at all**: a file with too few names, or without the
  other names, is refused and the copy we have stays. No list yet, or
  one older than 3 days, is a `warn`, never a clean answer.
- **Names** (`Services/ofac.py`) are compared as words: accents, case,
  order, one-letter words and particles do not count, and one wrong
  letter in a word of five or more still fits. A person fits with a
  family name and a given name when the shorter name is all in the
  longer one, or when a part of it and the exact date of birth fit. A
  date of birth over 2 years off (5 for "circa") lets a partly matching
  name go, never the same full name. A company fits on all its words,
  or three or more; people on the list count for a personal check on
  the whole name only. OFAC's "weak" other names (in the remarks, in
  quotes) are not searched: OFAC itself does not expect it.
- **A fit blocks for everyone, and only a manager
  (`check_cashing_manage.update`) answers**, with a note, one entry at a
  time: `not_same` or `same`. Nothing ever decides by itself that
  someone is the person on the list, and no tick goes around it. "Not
  accepted" is still saved.
- **Answers are only added** (`msb_ofac_decision`), with the name, date
  of birth and entry as they were; the latest counts. `not_same` is
  asked again when any of the three changes. `same` holds, whatever the
  profile says later, until a manager answers again or the entry leaves
  the list. They belong to the party's home store and are shared across
  the umbrella.
- **Each check keeps `ofac_list_at`**, how fresh the list was when its
  names were compared; empty = not compared. Correcting the check's
  customer or company empties it.
- The reports to OFAC themselves (10 business days) are the store's;
  the popup says so and links OFAC's hotline page. No phone number is
  written here: it can change.
- **Purge**: answers go with the store; those of a customer or company
  that moves to a sibling move with it.

## Checks and reports

- **Checks** (`/check-cashing/checks`, a desk page): every check of the
  umbrella, today by default; `GET /checks` takes a store-day range
  (`from`, `to`) and a live search on customer, company or check number
  (two characters at least). The period's totals sit on top, for
  whoever also has Reports. A row opens the check.
- **The report** (`GET /check-cashing/report?from=&to=&store_id=`,
  `Services/reports.py`, read only): cashed / not accepted / voided
  counts, amount, fees and cash paid out, each store, each day, the five
  busiest companies and customers, and bad checks (open now and still
  owed; sent back and paid back in the period). Days are store days;
  the period defaults to this month (`resolve_period`).
- **Any device** (owner, 2026-11-11: owners read it on their phones):
  the report is the one check cashing route besides the device routes
  without `require_check_device`. It changes nothing and shows no ID
  numbers or pictures. Same module switch, `check_cashing_checks.read`
  and `reports.read`;
  the Accountant is refused. Only stores with check cashing on are in
  it; `store_id` must be one of them (403).
- **Who**: an Admin or cashier with the read right sees their umbrella
  (the stores linked to theirs). The back office link is "Check cashing
  report" in the MSB group (admins, flag `check_desk`). There is no
  store-less owner view any more (owner, 2026-12-04: no owner role).

## One computer

Check cashing works on ONE activated computer per store (owner,
2026-11-09: "if anyone can login anywhere then check cashing will be
misused"). A password alone never opens it.

- **The key** (owner, 2026-12-23: "it cannot be installed in more than
  1 place") lives in the DineroBook Check Desk Windows app
  (`desktop/windows`, `MachineKey`): made in the computer's security
  chip (TPM; Windows' key store on a PC without one), never exportable.
  `msb_check_device.public_key` holds its public half.
- **The proof**: the page asks `GET /device/challenge` (a signed token,
  this store, 2 minutes), the app signs `dinerobook-check-desk:v1:` +
  the challenge, `POST /device/prove` checks it and sets an httpOnly,
  `SameSite=Strict` cookie `db_check_device_<store_id>`, path
  `/api/v2/check-cashing`, good for 15 minutes (`PROOF_TTL`; `Secure` in
  production). Every SPA call proves again when the last one is over 5
  minutes old (`frontend/src/api/checkCashing.ts` `proveDevice`), so a
  copied browser or cookie opens nothing after that. One key can serve
  several stores of an owner, each activated on its own.
- **Only the app is activated**: `POST /device/activate` without a good
  signature is 409, and the SPA gives a plain browser the installer. A
  computer activated in a browser before the app (`public_key` NULL:
  the cookie is a random key, its sha256 in `token_hash`) keeps working
  until another takes over. `Services/device.py` is the only writer.
- **Moving**: to a computer with another key, once in 30 days
  (`MOVE_EVERY`; owner, 2026-12-23), then 409. Not a move: the first
  computer, the same computer again, a browser's computer going over to
  the app. Switching off does not get around it. The platform allows one
  more (`POST /superadmin/stores/{id}/check-computer/allow-move`,
  `sa_stores.update`, audited; the store's Modules tab), used up by the
  next move.
- **The gate** is `require_check_device` on every check cashing router
  except the device routes and the view-only report (below): without the store's live key, 403 "This
  computer is not activated for check cashing." or "Check cashing is
  locked to <name>. An Admin can move it to this computer." It runs
  after the module switch (module off keeps its own 403) and refreshes
  `last_seen_at` every 10 minutes. The superadmin is exempt (support).
  The back office never checks the key.
- **Device routes**: `GET /device`, `GET /device/challenge` and
  `POST /device/prove` (any check cashing right: is this the
  computer?), `POST /device/activate` and
  `POST /device/switch-off` (`check_cashing_manage.update` only).
  Activating revokes the old computer at once (its key opens nothing
  any more); the SPA asks in a popup before moving. Switching off
  with nothing active is 409.
- **Desktop only**: activation refuses a phone or tablet browser (409,
  by User-Agent); the SPA refuses windows under 1024 px. The cookie is
  the lock; the screen size check is convenience.
- Revoked rows are kept (history); devices purge with the store.

## Pictures

`msb_check_picture` holds the front and back of a check, the front and
back of an ID, and the customer's photo. `Services/pictures.py` is the
only writer. During the pilot the bytes live in the row (owner,
2026-11-09: pictures in the cloud until the scanner program can keep
them on the store PC).

- **Every picture is re-encoded** (`clean_picture`): JPEG, PNG or WebP
  only, at most 8 MB sent and 40 million pixels; opened, turned
  upright, saved again as JPEG at most 1,600 px on the long side with
  no metadata (camera, place, time). What is stored is never the file
  as sent. Anything else is 409; bad base64 is 422.
- **Check pictures** (`check_front`, `check_back`) are saved first
  (`POST /pictures`, `check_cashing.create`) and join the check when it
  is saved (`picture_ids` on `POST /checks`, cashed or not accepted):
  taken at this store, a check side, not on another check, one of each
  side, or the whole save is refused (409). One never attached is
  removed after a day.
- **ID pictures** (`id_front`, `id_back`) belong to one of the
  customer's IDs, the **photo** to the customer (`check_cashing.update`;
  audited `add_check_customer_picture`, ID number masked). A new one
  replaces the old, which is kept (`replaced_at`) as history. Removing
  an ID removes its pictures.
- **Looking** (`GET /pictures/{id}`, `check_cashing.read`): any store of
  the owner umbrella, like the customer; `Cache-Control: no-store`.
  Same module switch and computer lock as every check cashing route.
- **The camera**: the SPA takes pictures with the store PC's webcam,
  which is why `Permissions-Policy` allows `camera=(self)` (our pages
  only); a file works too.
- **Purge**: pictures go first. Before that, a customer's pictures
  follow them to the sibling store they move to, and pictures other
  stores took of a customer being deleted go with them
  (`rehome_pictures`).

## Scanner

The scanner is the default way a check gets in (owner, 2026-11-10/11:
"open the app, hit Enter, and the machine is ready to take the check").
It runs through the DineroBook Check Desk Windows app
(`desktop/windows`): a WebView2 window on this site plus MagTek's
`MTXMLMCR.dll` for the Excella. The server knows nothing of it; a
scanned check is saved like a typed one (`micr` holds the line as read
or typed, the pictures go through `POST /pictures`).

- **Messages** (`frontend/src/lib/scanner.ts` ↔ `ScannerBridge`): the
  page posts `{"type":"scanner.status"|"scanner.scan","id":n}` or
  `{"type":"scanner.cancel"}` through `window.chrome.webview`; each
  request with an id gets one `{"type":"scanner.reply","id":n,"ok":…}`:
  `status` `ready`/`not_connected`, or `micr`
  `{raw, routing, account, number, amount_cents}` plus `front`/`back`
  base64 JPEGs, or `error` `not_connected`/`no_check`/`jam`/`busy`/
  `failed`. One scan at a time; cancel ends the waiting one with
  `no_check`. Since 1.1.0 the page may also ask `scanner.info`
  (`problem` `looking`/`no_driver`/`bad_driver`/`not_found`/
  `no_answer`, or `model`, `serial`, `firmware`), `app.info` (`version`
  and the `update` that waits, answered with `app.reply`) and
  `app.restart` (put that update in now). An older app answers none of
  the three: the page treats silence as "too old to say", never as "no
  scanner". Every status answer comes within 4 seconds, whatever the
  scanner does.
- **The app is check cashing only** (owner, 2026-12-23): inside it
  (`inDesktopApp()`) there is no "Back office" switch, a back office
  address goes to Cash a check, and the search and the bell list only
  check cashing (`AppShell`).
- **No check cashing, no way in** (owner, 2026-12-26): the app's
  sign-in refuses a store without check cashing, or a login without
  `check_cashing.read`, with the reason (Auth INVARIANTS "Signing in to
  Check Desk"). Someone who loses it while signed in gets one screen
  that says so, with "Switch store" (only stores that have it) and "Sign
  out", never the back office's sidebar (`CheckAppOnly`).
- **Devices** (owner, 2026-12-26; `CheckCashingDevices`, Settings →
  Devices): the scanner's model or what is wrong and what to do, the
  cameras with a test and which one takes the pictures (kept on the
  computer, `lib/camera.ts`), the app's version. Nothing of the store is
  on it, so in the app it opens before the computer is activated, and
  for a cashier (`check_cashing.read`), who has it in the sidebar.
- **The window opens only this site**: any other address goes to the
  normal browser, only this site's pages may send scanner messages, the
  webcam is allowed for this site alone, and `home` must be https.
- **Cash a check** (`CheckScanBar`): in the app with a scanner the page
  opens with "Scan check" focused, and Enter (or Enter with nothing
  focused) scans; the numbers fill the boxes and the two pictures fill
  the check slots. Otherwise (a plain browser, or the scanner
  unplugged) the MICR line box has the focus and Enter fills the boxes
  through `parseMicrLine` (`frontend/src/lib/micr.ts`: the symbols ⑆ ⑈
  ⑇ typed as T, U, $; a business check's number in front; a routing
  number failing its check digit is filled but flagged). While the
  scanner is missing the page looks for it again every 10 seconds, so
  plugging it in is enough; a line being typed is never taken away.
  After a read
  the focus is on the amount, and Enter leads through what is missing
  (UI-STANDARDS §8 "Cash a check says what is next"); nothing is paid
  without the popup's yes. After a check
  is saved or cleared the focus goes back, so the next check is one
  Enter away. The cashier always sees the numbers and can correct them.
- The app is built, tested and released by
  `.github/workflows/check-desk.yml` as an installer at one fixed
  address (`CHECK_DESK_INSTALLER`) that keeps itself current
  (`desktop/windows/README.md`). A store downloads it from Store
  settings → Money services or from the lock screen in a browser, one
  block for both (`GetCheckDesk`). Signing and the Microsoft Store come
  later.

## Audit

Every change writes an operator-audit row: `create_check_customer`,
`update_check_customer`, `block_check_customer`, `trust_check_customer`,
`unblock_check_customer`, `add_check_customer_id`,
`update_check_customer_id`, `delete_check_customer_id`,
`create_check_company`, `update_check_company`, `block_check_company`,
`trust_check_company`, `unblock_check_company`,
`update_check_cashing_settings`, `cash_check`, `decline_check`,
`void_check`, `report_bad_check`, `add_bad_check_payment`,
`write_off_bad_check`, `add_check_customer_picture`,
`update_check`, `delete_check`, `update_bad_check`, `delete_bad_check`,
`delete_bad_check_payment`, `undo_bad_check_write_off`,
`correct_check_ctr`, `delete_check_customer`, `delete_check_company`,
`update_check_customer_ctr` (summary: type and masked number when a
new one was typed), `reveal_check_customer_tin`, `file_check_ctr`, `decide_check_ofac`, `activate_check_device` (summary names the computer it
replaces), `switch_off_check_device`; the platform's
`allow_check_device_move` is in the superadmin log. ID numbers in summaries are masked. Check pictures show as "N pictures" in the
`cash_check` / `decline_check` summary.

Tests: `tests/Modules/CheckCashing/`.

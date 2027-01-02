# UI control & pattern standards — ONE way to do each thing

**Binding for all future development.** For every kind of data and
every kind of feedback there is exactly ONE control / pattern. If a
screen needs something this file doesn't cover, add the rule here in
the same PR that introduces it — never invent a second way to render
something that already has a row below.

The kit (`frontend/src/components/ui/index.tsx`) is the only place
controls come from. If the kit lacks a primitive you need, add it to
the kit first, then use it — never hand-roll one in a route.

---

## 1. Controls by data type

| Data | Control | Never |
|---|---|---|
| Boolean **setting** (feature/preference that applies immediately or on save: `enabled`, `enforce_business_hours`, `require_passkey`, theme, auto_post) | `<Switch>` | On/Off or Yes/No `<Select>`; radio pairs |
| A **fact the person cannot edit** (a transfer's details, the plan on Billing, a profile's role and dates) | `<InfoList>` of `<InfoRow label value mono? emphasis?>`: label muted on the left, value on the right, a thin line between rows, a `<dl>` (owner, 2026-12-09, after the PaceUI study) | a disabled `<Input>` showing the value; a page's own `DetailRow` / `InfoRow` |
| A **page of preferences** (several on/off settings, e.g. Account → Notifications) | one card of switch rows: each row a bordered box with a title, ONE short line and its `<Switch>`es on the right (labelled, e.g. "Email" / "Push"; under the text on a phone), grouped under small headings ("Your account", "Your store"). A setting that cannot reach this person is left out, not shown disabled with a note (owner, 2026-12-09, after the PaceUI study) | a checkbox matrix with column headers; status pills repeating what the switches show; a reference table that repeats the switches |
| Boolean **attribute of a record in a form** (`taxable`, `is_ebt`, `reconciled`, `is_active` on an edit form, "update costs") | `<Checkbox>` | Yes/No `<Select>`; radio pairs |
| Boolean **selection** ("include this row", store pickers, matrix cells) | `<Checkbox>` (with `aria-label` when the row provides the visible label) | raw `<input type="checkbox">` |
| Boolean toggled **from a table row** | `<RowActions>` item ("Disable"/"Enable") | a Switch inside a table cell |
| Enum (3+ meaningful values) | `<Select>` | radios for >2 options unless all options must be visible at once |
| Two-to-four **modes that change what's below** (not a boolean) | radio group or `<TabsButton>` segmented control | — |
| One of two-to-four **values of a field** that is not a boolean, where seeing every option is the point ("In" / "Out" / "Don't show" for a department that waits on the Chart of accounts; "Not paid yet" / "Cash" / "Check" / "Bank") | `<SegmentedControl>` (real buttons with `aria-pressed`, a named group; an `icon` stands before the word, never instead of it; `tone: "warning"` for the side that takes away; `boxes` when nothing is chosen for the person yet, so both read as buttons), under a label in a `<Field group>` | a two-option `<Select>`; a page's own button pair |
| Free text | `<Field>` + `<Input>` / `<Textarea>` | raw inputs |
| Money | `<MoneyInput>` — reads as money ("1,250.50") when not being typed in, the plain number while typing (owner, 2026-12-17); after Tab all of it is marked, so typing replaces it | raw number inputs |
| Date | `<DateInput>` | raw `type="date"` |
| A **period** a page reads (from – to) | `<DateRangePicker>` (presets this / last month, quarter, year, last 30 days + two calendars; periods from `lib/dateRanges.ts`, the store's day). A list the server caps passes a shared preset list that fits (`DAY_LIST_PRESETS`: today, yesterday, last 7 / 30 days, this / last month; `LONG_LIST_PRESETS` adds quarters and years) and `maxDays`; a list that shows everything until somebody asks for some days passes `allDates` ("All dates" first, an empty range; Purchases); the page checks its range with `rangeProblem` and shows it as the Dates field's error, never a "Could not load" (the register's lists: `RegisterRangeField`) | two loose `<DateInput>`s; a page's own preset list |
| A **range of days to act on** where some days are locked (Developer → Files → Delete files: days not booked yet, the open day and later) | two `<DateInput isDayDisabled>` in `<Field>`s: the calendars grey the locked days out, a locked day typed by hand is the field's `error`, and the server re-checks the range | `<DateRangePicker>` (its presets would hold locked days); a page's own calendar |
| Phone | `<PhoneField>` | — |
| One of the store's own lists from Settings (money transfer companies, transfer countries) | `<StoreListField>` over `useTransferChoices()` | hard-coded options in the SPA |

Radio-for-a-boolean is banned: a two-option radio group whose value is
a single `true/false` is a `<Checkbox>` (form) or `<Switch>` (setting).

### A figure that fills itself stays open
(owner, 2026-12-22: "auto fill ho jaye khud, agar garbar ho toh change
kar ke save".) A figure the bank, the register, an invoice or a formula
gives is filled in for the person, and can be changed:

- Never lock or hide a box because something fills it. Changing it and
  saving is enough; the person's figure then counts, also when more
  arrives later.
- The automatic figure stays readable under it ("Automatic: $200.00"),
  with one button back ("Use the automatic figure").
- A store with no bank feed and no counts gets the same whole page.
  On the Retail P&L what nobody counted is one calm sentence, never a
  loss. The day books differ (§3 "Day books — one frame"): the MSB
  daily book shows an over / short nobody counted without red, the
  Retail Daily book shows it green or red all the same (owner,
  2026-12-24).
- The Monthly P&L (`EditMonthly`), the Retail P&L
  (`RetailPLFigureForm`) and the Daily book's register figures (§3)
  are the examples.

### Explanations go behind the (i)

Owner, 2026-12-23: long explaining texts made every screen heavy.

| Text | Where |
|---|---|
| How a page, box or tab works, where a number comes from, why a box is there | behind the (i): `tip=` on `<PageHeader>`, `<Section>` / `<SectionTitle>`, `<Field>`, `<TabsBar>` (the open tab), or `<InfoTip>` beside the words it explains |
| Error, warning before something is deleted or money moves, empty state's next step, legal text, a format needed while typing (`hint`) | on the page, one short sentence |
| Text that repeats the title or the button | nowhere |

A page's `subtitle` is a fact about this record or period, never an
explanation. The (i) opens on hover, focus and tap (`openOnTap`), so a
phone reads it too. A popup's lead is one short sentence with the
`<InfoTip>` after it. An (i) beside a switch sits next to it, never
inside its label. `consistencyGuards.test.ts` fails on a new `hint`,
`subtitle`, note, info alert or paragraph over 90 characters: `LATER`
holds the screens not swept yet and only gets shorter; `KEEP` holds the
warnings and states that must be read on the page. The public home
page (`site.*`) is exempt: its words are its content.

### Fields — one anatomy, every state

Every form control sits in a `<Field label hint error required>`
(owner's "forms have usability problems" pass, 2026-11-19). The kit
draws the rest, the same on every screen:

- **Label above, then the control, then the hint, then the error.**
  The hint and the error are outside the `<label>` and the kit
  controls (`Input`, `Select`, `Textarea`, `MoneyInput`, `Checkbox`)
  point at them with `aria-describedby` (`components/ui/fieldContext.ts`),
  so a screen reader reads the label as the name and the help as the
  description. Never put help text or an error inside `label=`.
- **A group of buttons** (`<SegmentedControl>`) sits in a `<Field
  group>`: a plain `<label>` would press the first button when its text
  is clicked. The hint and the error are read out with the group.
- **Required** is `<Field required>`: one quiet `*` after the label and
  `aria-required` on the control. Never type `*` into a label string.
  A form marks the smaller group: `required` when most fields are
  optional (Add employee), "(optional)" in the label when most are
  required (New returned check).
- **Error** (`error=`, or `highlight` when the message is elsewhere):
  red label, red box edge (kept while focused, with a red glow), an
  alert icon before the message so the state never rests on colour,
  and `aria-invalid` on the control.
- **States come from the `.ds-input` rule** (`ui.css`): hover darkens
  the edge, keyboard focus is the neon edge + glow, read-only boxes take
  the card colour (they read as a value), disabled boxes dim to 60 %.
  `inputStyle` (`tokens.ts`) holds sizing only — a colour, border or
  padding written inline beats every state rule, so don't.
- **One height.** Input, Select, the date box and a `md` Button are all
  2.5rem, so a field and its button ("Link store") line up in a row.
- **Every control shows keyboard focus**: the money box draws it on its
  `$` + input frame (`.ds-money:focus-within`), a Switch on its track.
- **A date box shows its calendar mark** (`DateInput`), so it reads as
  a picker, not a text box. The calendar opens by itself only on a box
  that is fine: over one with an error it would hide the reason.
- **A password box has an eye** (owner, 2026-12-09, after the PaceUI
  study): every password is the kit `<PasswordInput>` (show / hide,
  `aria-pressed`), never a bare `<Input type="password">`
  (`consistencyGuards.test.ts`; the check-cashing TIN box is a masked
  ID, not a password). A NEW password has `<PasswordRules value
  confirm>` under it: the server's real rule (8 characters) and, with a
  second box, "Both passwords match", ticked off live. Never list a
  rule the server does not enforce.
- A checkbox inside a `<Field>` in a row of boxes sits on the boxes'
  text line (`.ds-field .ds-checkbox`).

## 2. Feedback

| Event | Pattern |
|---|---|
| Save/mutation succeeded, staying on page | `useToast()` `tone: "success"` |
| Save succeeded, navigating away | toast FIRST, then navigate (see `StoreFormModal`: it closes, then opens the new store) |
| Fetch failed (page/table data) | `<ErrorState message onRetry>` — always with retry; never `EmptyState` |
| Mutation/form failed | `<Alert tone="error">` (root) + `<Field error>` (per-field) |
| Something the person can do about a notice | the button(s) under the words in the `<Alert>`, inside `<div className="ds-alert-actions">` — never a page's own spacing class |
| Data loading | list/table routes: `<TableStates>` (skeleton→error→empty); a whole page waiting for its data: `<PageSkeleton header={false} />` under its own title (a grey outline of figure cards and a table); a page's code loading: the shell's `<PageSkeleton />` (App.tsx, the sidebar and top bar stay); a small wait inside a card: `<Loading />`. Never bare "Loading…" text, never an info Alert, never a lone spinner for a whole page (owner, 2026-12-09, after the PaceUI study) |
| Zero rows (whole region: table, tab pane, page section) | `<EmptyState title body>` — never an ad-hoc muted `<p>` |
| Zero rows (small in-card sub-list) or permission/scope gate | `<Empty>` |
| Taking a row off a list that is not saved yet | the cross at the row's end with its word, "Remove" (`CrossIcon`; an invoice line: `RemoveButton`): gone at once, no question, and a message offers "Undo", which puts it back where it was. A double click takes one row, not the next one under the pointer |
| Destructive action | `<ConfirmDialog>` (deleting a record of a list: `<ConfirmDelete>`, below) — never `window.confirm` / `alert()`. The title asks the question ("Delete this rule?", "Disconnect this bank?"), the confirm button repeats the verb ("Delete", "Disconnect"), and a destructive verb (Delete, Remove, Disconnect, Revoke, Deactivate, Unlink, Unpair) gets `confirmTone="danger"` (red) |
| Buttons at the bottom of a popup | `<Modal actions={…}>`, or `<ModalActions>` as the last child when the body is a `<form>` (the submit button must sit inside it). Cancel first, the primary action last, right-aligned, wrapping on a phone. The row stays pinned to the bottom of a long popup while the fields scroll behind it. Never a page-local `.modalActions` class or an inline flex row |
| Leaving a popup | every `<Modal>` has the ✕ in its top-right corner ("Close window", disabled while `disabled`), besides Escape and the backdrop. It is last in the DOM, so the first field still takes focus on open. Never a second hand-made ✕ |
| A popup's size | the card never grows past the window: its max height is the whole card (`box-sizing: border-box`; before 2026-11-19 a long popup was ~3rem taller than the screen and lost its title and Save off the edges). Widths: `sm` / `md` / `lg` for confirms, short forms, long forms; `xl` for a wide grid of inputs (the daily book's Services table) or cards that need the room (Add item). Nothing inside a popup scrolls sideways except a table in its own wrapper |
| A popup taller than the window | three parts: the header (title + ✕) and the button row stay put and only the body between them scrolls, with a scrollbar you can see. While more is below, the content fades into the button row and the row's edge darkens; once scrolled, a line runs under the header. Tab scrolls a field clear of a pinned row (`scroll-padding`). Never a popup whose last fields sit behind Save with nothing saying it scrolls (Add a department, owner's report 2026-11-19) |
| A popup on a phone (≤480px) | a sheet from the bottom edge, full width, rounded on top, as tall as the screen allows — the same shape as the row-actions sheet |
| Where focus lands in a popup | on the first field — not on a label's (i) button (its tip then covered the box) and not on a date box (its calendar then covered the buttons). No field: the first button; only a date box: the card. The kit does this; never set focus by hand, but one that opens with some boxes filled in goes to the first one that is not (`ItemForm` `startAt`). Closed, the cursor goes back to what had it before the popup (`<Modal>` remembers it), or to what `focusAfter` names; never to nowhere, where the next scan or key is lost. A question whose first button is the risky one ("Verify anyway"), or that has no safe one, names what gets the focus with `data-first-focus` |
| A double click on what opens a popup | leaves it open: for half a second a press on the backdrop is that click's second press, not a wish to close (2026-12-29: every "+ Add" popup closed the moment it had opened). The kit does this |
| Every button row in a popup | is `<ModalActions>` — a form shown only in popups (`BankRuleForm`, the daily book's box editors) uses it too, never `<FormActions>` or a page-local save row, so Save stays pinned. Passing `<ModalActions>` to `actions=` draws one row, not a row in a row |
| Tabs inside a popup or a box | `<TabsBar wrap>`: they wrap onto a second line instead of hiding the last tab behind a 4px scrollbar (daily book `BoxTabs`) |
| A page's tab strip on a phone | scrolls sideways, and `<TabsBar>` scrolls the open tab into view, so Settings → Billing never opens with "Billing" off-screen (QA, 2026-12-03) |
| The round help button (bottom-right) | nothing the person needs sits under it: `PageShell` leaves 5.5rem at the bottom of every page and a pinned `<FormActions>` bar keeps its right end clear; on a phone it slides out while the person scrolls down and comes back when they scroll up, so it never sits on a card's figure (owner, 2026-12-12) |
| Form has edits that are not saved | the unsaved-changes guard — see "Unsaved changes" below |
| A page that can't be shown | the ONE whole-page state, `<StatusPage>` (`src/components/StatusPage.tsx`): a big code, a title, one sentence and the way out, the sidebar still around it. Never a silent redirect, a blank page or a lone "Retry" (owner, 2026-12-09); the one exception is `/dashboard`, where signing in puts everyone: a person without its box goes on to their own home page (`lib/home.ts`). The pages: unknown address → 404 (`routes/NotFound.tsx`, back to the person's own home page); a page their access doesn't include → `<NoAccessPage>` (403, from `<Gate>`); a platform login with no store on one store's page → `<StorePageForPlatform>` (Open Stores, where Sign in as is; `isStorePageForPlatform` in `lib/access.ts`); a page that threw while drawing → `<CrashPage>` (Retry + Reload, from `RouteErrorBoundary`) |
| The server failed or can't be reached | `api()` turns it into words: no answer → "Can't reach DineroBook…" (status 0); 502 / 503 / 504 → "DineroBook is updating or busy…"; any other 5xx with no reason → "Something went wrong on our side…". A reason the server gives is kept. The words are the app's own, `t("status.…")` in both languages (`serverMessages.ts` holds only sentences the server sends). Never "Request failed (502)" or "Failed to fetch" |

### Popup or page — Add opens a popup

Owner's standard (2026-12-03, from "Add new store" opening
`/superadmin/stores/new`; made app-wide 2026-12-04 after "Add
employee" still opened `/app/employees/new`: "Don't just fix the Add
Employee button in isolation"): **Add always opens a popup on the
page that lists the thing**, in every portal. Clicking Add never takes
the person somewhere else, and Cancel never has to find the way back.

The only Adds that keep a page are forms that need the room:

| Add | Why it is a page |
|---|---|
| Transfer (`/transfers/new`, and its edit) | running money entry with the customer lookup |
| ACH batch (`/batches/new`) | the batch picks its transfers from a list |
| Purchase invoice (`/purchase-invoices/new`) | step by step: what the paper says, everything on it scanned in one go (or "By hand"), then the list with its costs, tax and total |
| Returned-check batch (`/return-checks/batches/new`) | one row per check the bank sent back |
| Role and staff role (`/team/roles/new`, `/superadmin/staff/roles/new`) | a whole permission grid, one card per part |
| Check cashing customer / company (`/check-cashing/*/new`) | desk-app screens (`DeskPage`) |
| Daily book, monthly P&L (`/daily/edit`, `/monthly/edit`) | money entry the person works through |

**A list that holds other records opens as a page with them in it**
(owner, 2026-12-25, a price book category and price group: "bar bar
back and forth jana parta hai"). Its name is asked in a popup; saving
opens its page, which says how many it has, lists them, and puts them in
and takes them out right there: a scan box (`ScanBox`), "Choose items"
(`ItemPicker`: search, a tick on what is in it, ticks kept across
searches and pages, one Save) and "Take out" on the row. Never send a
person to each record to set the list on it. Pattern:
`routes/ItemListPage.tsx`.

Everything else is a popup: add / edit store (`StoreFormModal`), add
employee (`EmployeeFormModal`), add returned check
(`ReturnCheckFormModal`, on the list and on a batch's page with the
batch preset), staff logins, departments, bank rules, vendors, item
categories, price groups, products, fuel grades, payroll entries,
planned shifts (never a form inside the day's own narrow column, where
the times were cut off), announcements, tickets, and the price book item
(`AddItemModal`; owner, 2026-12-30: "medium ya large popup ... takay usko
redirect nahi hona phare"). It opens over whatever asked for it: the price
book, a category, a price group, Count stock, another item. What that page
held stays as it was.

**A list of things that each have several settings shows summary
rows, and the row opens a popup** (Money services → companies,
2026-12-14): the table shows one row per thing with what matters at a
glance (pills for what it handles, its status); clicking the row opens
the popup with every setting, Add opens the same popup empty, and
Remove sits in the row's `<RowActions>` behind a `<ConfirmDialog>`.
Never a stack of switches per row inline in the table.

**All MSB setup lives in Store settings → Money services** (owner,
2026-12-14: "everything related to MSB setup stays in the same spot").
The tab shows only where the store has the money services module and
is gated by its own box (`money_services`). A setting another page
already owns (check cashing settings, bank rules, Setup → Categories, TV
display) is linked from its "Also set up elsewhere" card, never copied
onto the tab. A setting that only seeds another form (the default
returned check fee) lives here and is a starting value there: the
person can still change it, and it never counts as an unsaved change
on the form it fills.

**Every form that makes a login asks the same five fields** (owner,
2026-12-06: "users jo ban rae Kahi per bhi sub ki form field same
rakho AUR address ko option rakhna. email toh lazmi required ho"):
Full name and Email required, Phone and Address optional, Password of
8 or more. The superadmin's staff form, Add store (the first Admin),
sign-up and the invite's sign-up link all render `<LoginFields>`
(`components/LoginFields.tsx`), check it with `loginFieldErrors` and
put the server's refusals on its boxes with `serverFieldErrors`
(`lib/loginFields.ts`); the server checks the same rules
(`api/Modules/Auth/Services/new_login.py`). The person signs in with
the email, so there is no username box anywhere. On an existing login
the block is in edit mode: the sign-in name (and a store login's phone)
is shown, not typed, and a blank password keeps the current one.
A form that adds its own required field (the staff form's Role) puts
it right after the email with `afterEmail`, and may fold the optional
phone and address under one "Phone and address (optional)" line with
`foldOptional` (a kit `<Disclosure>` that opens by itself when one of
them has an error), so the popup shows only what must be filled.
Never build a second set of login fields.

**Everybody at a store is on Employees once** (owner, 2026-12-28:
"banda ek hi bar banega, admin bhi ek terha ka employee hi ha"). One
list: Admins, employees, people with no login and people from other
stores (`From another store` pill; their row and page offer Change role
and Remove from this store, `components/StoreMember.tsx`). A waiting
invite is a pill on the person's own line; only an invite of nobody on
the list is listed below it. No second list of "logins", and no button
that makes a record for one. Adding a person whose email is already here
opens that person's page and says why; the popup never makes a second.
A login shows what it signs in with once: `signInNames`
(`lib/signInNames.ts`), never the username and the same email side by
side.

**On payroll is a switch, and the pay boxes follow it** (owner,
2026-12-28). `EmployeePayrollFields` shows the rate, hire date and pay
schedule only while "This person is on payroll" is on; switched off, what
was typed is kept. A form that makes a payroll entry offers only the
people who are on it, and says where to switch it on when nobody is.

**A store's person is one record, signed in by invitation** (owner,
2026-12-09: "User aur employee dono ek hi ha toh dono ki field same hi
kardo merge kardo"; "invitation"). Employees → Add employee is the one
form for a person (`EmployeeFormModal`): Profile, Payroll and "Can
sign in" (`EmployeeSignInFields`). Ticked, the email is required and
the role is the store's Admin or one of its roles; the record is made
and its invite sent (`store_employee_id`), and the person sets their
own password from the email. The same invite is on the person's page,
Sign-in tab, while they have no sign-in. No store form types a
password for someone else: `/admin/users/new` opens Add employee. A
login's access (`LoginAccessFields`) holds only what is the login's own:
the role picker, custom access and the active switch, with the sign-in
shown (owner, 2026-12-09: the two pages showed the same fields). It is
right on the card of the person's "Login & access" tab, with Unlink
login beside the sign-in and the page's one Save (owner, 2026-12-23:
no popup and no button that opens one; what a tab holds is on the
tab); `/admin/users/:uid/edit` shows the same boxes on a page for an
old bookmark. The record's name, email, phone and
address are the login's too (the server keeps both rows in step,
`api/Modules/Admin/Services/employees.py`), and the person's Profile
card carries the login's new password (blank keeps it).

**Every address is the US standard, in one block** (owner, 2026-12-07:
"address wala kardo jo usa ka standard ha dono per karna user aur
store dono per"; 2026-12-09, the employee record too: "jo usa mein
standard ha ... user mein ushi ko follow karona"). USPS Publication 28 and the web's autofill names:
Address line 1, Address line 2 (apt, suite, unit), City, State (a
picker of the USPS codes) and ZIP code (5 digits or ZIP+4). Every part
is optional; a state off the list or a malformed ZIP is refused by
`addressErrors` (`lib/address.ts`) and by the server
(`api/Core/Address.py`), naming the part. `<AddressFields>`
(`components/AddressFields.tsx`) draws it, with `autocomplete` set on
each box so the browser can fill it in; `formatAddress` writes it on
one line ("123 Main St, Ste 4, Houston, TX 77001") wherever a store or
a person's address is shown. A login's (`<LoginFields>`), a store's
(Settings, the superadmin's store form) and the check cashing CTR
filer's address all render it. The one exception is a check customer's
CTR address (`CtrDetails`), which takes a foreign address and a
country. Never a single free-text address box.

**Editing stays on the record's own page** when that page carries
more than the form — tabs, history, actions around it: an employee
(Profile, Payroll, Login), a returned check (status, paybacks), a
price book item (purchases, price history, stock), a transfer. The popup
and that page render the SAME fields component (`EmployeeFields`,
`ReturnCheckFields`, `ItemForm`), so they never drift apart.

How the popup is built:

- the form is ONE component (adds, and edits too when editing is
  equally short: `storeId` null = add);
- the page mounts it only while open, so each open starts fresh;
- `<Modal size="md|lg">` (`lg` past about eight fields) with a
  `<form className="ds-form">` body, fields in `Section`s, and
  `<ModalActions>` (Cancel, then the primary) as its last child;
- the Add button sits in the page header with the same `perm` the old
  link had, so someone who may not add never sees it;
- on success: toast, refresh the queries the change touches, close.
  After Add it may open the new thing's page. A popup that stays for the
  next one is not closed by a press on that toast (`Modal` sees to it);
- no unsaved guard: closing a popup is explicit. The exception is a long
  one, which somebody fills for minutes and a click beside it would empty
  (Add item): `useUnsavedGuard`, with every way out through
  `guard.confirmLeave`, its `<ConfirmDialog>` inside the popup, and the
  button says what it does: "Close without saving", or "Add the other
  item" where the popup stays.

**An item and a purchase invoice take nothing while they are saved**
(`inert={busy}` on the `<form>`, and on the box over it that finds an
item): what changes then would not be on what is saved. A scan is heard
all the same, and answered once the save is settled. An item that is
refused after the person went to another page is told there, in a toast
that stays ("Cola was not saved. ...": `useItemForm.ts`).

**A form never dead-ends on a missing record** (purchase invoice,
2026-12-17): when the thing a form needs is not set up yet, the form
adds it in the list's OWN popup and carries on with it picked. One
component does it, `<PickOrAdd>` (`components/PickOrAdd.tsx`): the picker
with the "+ Add vendor" button beside it (under it where the picked name
would not fit whole: a phone, half of a popup's form), never an
"add" hidden among the choices. The popup is the list's own (`VendorModal`,
`DepartmentModal`, `ItemListModal`), the button shows only to someone who
may add there. Who may not add one, in a store that has none, reads who
does. Never a second copy of the form, and never "go to the other page
first".

**A flow is whole before it is done** (owner, 2026-12-28: "new product
add karne ka button nahi dala toh flow complete nahi huwa na"): list
everything a person does with the thing, each by scanner and by hand,
and look for its button on every step where it can happen, not only on
the last. A person who may only look opens it too, as a page to read
(`InvoiceView`): no boxes, no dead end at a list whose rows do nothing.
What is left to do somewhere else is one press away (a toast's
`action`, "Check them").

**Work that comes in one after the other never stops for one of them**
(purchase invoice, owner 2026-12-26 and 2026-12-30): a person with a
scanner in the hand looks at the shelf, not at the screen. While they
scan, a scan is a row (the UPC, how many, a cross) and nothing is asked,
of them or of the server: "Next" looks everything up at once and the list
then says what is known and what is new. A new one is marked "New item"
with one button on it ("Add as a new item"); "3 new items to finish"
stands over the lines, with "Finish them" (one popup after the other) and
one department for all. No popup opens between two scans. Save keeps it
unfinished; only the step that makes it count (Verify) asks for what is
missing.

**A long form that starts with a scanner goes step by step** (purchase
invoice, owner 2026-12-28): first what identifies the thing, then two big
buttons, "Scan" and "By hand", each with a line that says what it does;
the scanning shows only what a scan needs (the UPC and how many), and the
full list comes after "Next". The list has its "Back" to the scanning, and
the scanning its "Back" to the first step until the list was seen (the
first step's boxes stand over the list too); it loses
nothing: what is wrong is put right where it was put in. A step that has
to ask the server first is busy meanwhile, and stays where it is with the
reason when it could not ask. The steps are said
under the title ("Step 2: scan the items"), a scan counts at every step,
and a saved record opens whole. Rows out of sight are not drawn
(`content-visibility: auto` on the row, with room at its edges for a focus
ring): the 500th scan is as quick as the first. Where the work is typing
new figures over old ones, the first click into a figure marks all of it
(`useMarkOnClick` on the form), as Tab does everywhere.

**Whatever a scan does, a hand can do** (owner, 2026-12-28): the box's
label stands over it, not only inside it, and says a name or a number
works too. In the list a search that finds nothing ends with the way on ("+ Add
"Blue cup" as a new item", `SuggestList`'s `footer`), and the same button stands under
the box, beside the other thing that has no UPC (a charge). Its popup
insists only on what the line cannot be without (name, number); the
cursor then goes to the first box of the new line.

**A page a scanner is used on hears it everywhere** (`useScanner`,
`src/lib/useScanner.ts`): a scanner types into whatever has the cursor
and then presses Enter, so a scan used to end in the cost that was just
typed, or pressed a popup's button. The hook takes every fast run of
keys that ends in Enter, puts the box back as it was and hands the code
over. `<ScanBox>` comes into sight with the answer under it, however far
down the person was. A scanner without a wire may stop for a moment
inside a code: what came before the stop belongs to it when the two
together are a whole UPC (its check digit), so half a UPC never becomes
an item. A question open at that moment is closed, not answered. A box that
asks for what is printed on the paper (the invoice number) says so with
`data-own-scan` and keeps it while it is empty.

An Add popup never has a route of its own. An old `/new` address
redirects to the list with the popup open (`NavigateToAdd` →
`?add=1`, read by `useAddPopup`, which also drops it on close and
never opens for someone without the right). A form that grows past the
popup becomes a page in the same PR that grows it, with the reason in
the PR and a line in the table above;
`src/lib/consistencyGuards.test.ts` fails on any other `/new` page
route.

### Unsaved changes — one guard on every form

Every page or inline form where someone types data that a Save
button stores uses the same guard. Owner's standard (2026-10-21):
"if a form is edited it says unsaved changes, and leaving or
refreshing warns that the changes will be lost."

```tsx
const { dirty, markSaved } = useDirtyBaseline(values, loaded); // or RHF isDirty
const guard = useUnsavedGuard(dirty && !busy, {
  message: "You have unsaved edits on this batch. Leave without saving?",
});
…
<FormActions guard={guard}>
  <Button tone="secondary" onClick={() => guard.confirmLeave(() => navigate(leftAt("/batches")))}>
    Cancel
  </Button>
  <Button type="submit" busy={busy}>Save</Button>
</FormActions>
// after a successful save:
guard.proceed(() => navigate(leftAt("/batches"), { replace: true }));
```

What the person gets, the same on every form:

- **The bar.** `<FormActions guard>` shows the warning
  `Unsaved changes` pill on its left while dirty and pins itself to
  the bottom of the window, so Save stays in reach on long forms
  (`sticky` keeps it pinned while clean too — the daily book). A
  `note` prop holds the clean-state hint. Never hand-write the pill,
  a "you have unsaved edits" line, or a second save bar. On a phone
  the bar keeps clear of the round help button in the bottom-right
  corner, so the main button is never under it. A form saved on its
  figures (a purchase invoice: what the lines add up to beside the
  paper's total) hands them to `summary`: they hold the left side all
  the time in place of the pill, the bar stays pinned, and Save does not
  move when a figure or an error appears.
- **Leaving inside the app** — sidebar, breadcrumb, Cancel link,
  back button, `navigate()` — is held by the one router blocker in
  `components/UnsavedChangesHost.tsx` (needs the data router in
  `main.tsx`) and confirmed with "Discard unsaved changes? — Keep
  editing / Leave". Only a change of page counts: a query-string
  change on the same page (a tab, a list's filters or page) keeps the
  form mounted and goes through. When the query names WHAT is being
  edited (the daily book's `?date=`), step it with
  `guard.confirmLeave`.
- **Refresh, tab close, typed URL** — the browser's own "Leave
  site?" prompt (`beforeunload`; browsers do not allow custom text).
- **The form's own Cancel / Back** goes through
  `guard.confirmLeave(fn)`, which also covers leaves that are not a
  route change (closing an inline form).

Rules:

- `dirty` means "differs from the last saved values", never "the
  person touched a field". `useDirtyBaseline(values, ready)` for
  useState forms — `ready` turns true only once the loaded values
  are in state (a `hydrated` flag set in the hydrate effect), and
  `markSaved()` after a save that stays on the page.
  react-hook-form forms pass `isDirty`.
- Gate on `&& !busy` so a save in flight never prompts, and wrap the
  post-save navigation in `guard.proceed(...)`.
- Sign-out never prompts (the session is already gone).
- Not guarded: sign-in / sign-up / password / 2FA screens, forms
  inside a `<Modal>` (closing one is explicit; a long one is guarded:
  "How the popup is built" above), autosave pages (the
  store daily book saves on blur), single-field row editors with
  their own Save (pay rate), and pick-then-push
  tools that hold no typed data (bulk permissions).
- `lib/sourceGuards.test.ts` fails on a `beforeunload` listener or
  an "Unsaved changes" label written outside the guard.

## 3. Status display

Pill tones carry ONE meaning each — the same status kind gets the
same tone on every screen:

| Semantic | Tone | Cell text |
|---|---|---|
| Live state: active / on / enabled / in-progress | `accent` | `Active` |
| Completed outcome: approved / settled / delivered / cleared / credited / resolved | `success` | — |
| Inactive / off / disabled / archived — NOT red; red is for failures | `neutral` | `Inactive` |
| Pending / expiring / needs attention | `warning` | — |
| Failed / rejected / cancelled / destructive | `negative` | — |
| Informational / secondary identity (accountant role, info) | `info` | — |

- Boolean table cells: `Active` / `Inactive` (lifecycle) — never
  `Yes`/`No`, `Disabled`, `✓`, or `—` — except dense matrices, where
  `✓` / `—` is the standard pair.
- Role pills: `admin → accent`, `employee → neutral`,
  `accountant → info` (a secondary, view-only identity);
  the platform roles `superadmin → warning`, `support → info` (never
  red — no role is a failure). One map: `ROLE_TONES` / `roleTone()`
  in `api/roles.ts`.
- Plan pills: `basic`/`pro → accent` (paying = live), `trial →
  warning`, `inactive → neutral`. One map: `PLAN_TONES` /
  `planTone()` in `api/billing.ts`.
- Tone maps shared by 2+ routes live in the API layer next to the
  type (see `TICKET_STATUS_TONES` in `api/support.ts`), not copied
  per route.

### Pills — one box, wraps inside its parent

Every status / tag pill is the kit `<Pill>` (or `<RolePill>` for a
role, `<BreakdownPills>` for the parts of a figure). Its box is ONE CSS
rule, `.ds-pill` in `components/ui/ui.css`, which both share:

- `width: fit-content; max-width: 100%; min-width: 0` — it hugs its
  text, and when its parent is narrower (a phone tile, a link inside a
  flex row) the words **wrap inside the pill**. Never `max-content` or
  `white-space: nowrap` on a pill: with them the pill counted its whole
  sentence as its smallest size, so its flex parent could not shrink it
  and "320 bank transactions to reconcile" ran out of the dashboard's
  Monthly P&L tile on a phone (2026-12-01).
- A word never breaks inside a pill: `overflow-wrap: break-word`,
  never `anywhere`. With `anywhere` a table column could shrink to one
  letter and "info" showed as "inf / o" (Announcements, QA
  2026-12-03); now a column is at least its longest word, and only a
  word longer than the whole box breaks.
- Radius `0.75rem`: fully round on one line, a neat capsule on two.
- A link or button wrapped around a pill gets `min-width: 0;
  max-width: 100%` so it can shrink with it. `KpiCard` is `min-width:
  0` itself, so a tile's value and pills wrap inside the tile.
- Never a page-local rounded tag class (`.statusPill`, `.currentTag`,
  `.chip`, `.statusBadge`, `.comingPill` were all removed onto
  `<Pill>`). `lib/consistencyGuards.test.ts` fails on a new fully
  rounded rule in a page's `.module.css`; the few left are listed there
  with why (buttons, a removable chip, a count circle, dots, the
  logged-out chrome's own `StatusPill`).

### Breakdown pills — the parts of a figure

When a total is made of parts (Cash / Check, Taxable / Non-taxable /
Sales tax, one per service), show the parts under it with
`<BreakdownPills parts={[{ label, amount, open? }]}>`: one small pill
per part, stacked in a column, the size of a status `<Pill>`, money via
`fmtMoney2`. Never a "Cash $X · Check $Y" text line, and never a list of
names without amounts.

- The colour is the part's **position** (`--db-series-1..5`), not a
  status. Status stays on `<Pill>` tones, beside the name.
- A part at zero **fades**, it is never hidden, so cards in a row keep
  their shape.
- `open: true` is money still outstanding and NOT in the total (owed
  to the store, checks on hold): it renders outlined.

### Charts

Two components draw every chart (owner, 2027-01-01):

- **Over time:** `<MoneyChart>`. A line over a fill that fades out, or
  `bars` for months, a loss in the loss colour. It follows the theme. Never
  a chart.js chart of a page's own.
- **What a total is made of:** `<RingChart>`, the raised 3D ring. 3D
  only, no flat version and no switch. The tilt makes the front slices
  look bigger, so the list under it with every amount and share is part
  of the chart. At most five parts and a grey "Other". The colours are
  `--db-ring-1..5`, checked for colour blind people in that order; a part
  keeps its colour when the period changes. Small parts under a figure in
  a box stay `<BreakdownPills>`.

Money is written out beside a chart, never only in it, and a total never
counts up.

A chart draws itself once it is scrolled into view, and slides to its new
shape when the period changes (owner, 2027-01-01). Both components get it
from `lib/chartMotion.ts`, at the kit's `--ds-dur-draw` (700 ms, for charts
only). The amounts around it are there from the start, and with less
motion asked for it is simply there.

### A button that opens a panel

Controls that stay open while you use them (a list's Filters, the
Dashboard's Customize) are `<PanelButton>`: the panel opens under the
button, each change applies at once, and a press beside it only closes it.

### Daily book boxes

Every box on the MSB daily book is a `<DailyBookTile>`
(`routes/DailyBookTile.tsx`): name, status pills beside the name, the
total, `<BreakdownPills>`. A box that holds more than one kind of thing
opens to `<BoxTabs>` — the kit's `TabsBar` / `TabsButton` with each tab
reading "Label · $amount" and the `(i)` tip for the active tab. Money
still owed lives on a tab of the box it comes back through (Owed to us
on Cash In, We owe on Cash Out, On hold on Check Deposits), never as a
box of its own. The one status pill for open money is
`<OpenStatusPill>`: red "N overdue" if any is overdue, else amber
"N open" / "N on hold". New daily book work starts from these.

A figure never leaves its box, at any window width. The tile header is
a two-column grid: the total keeps its own `auto` column on the right
and the name takes `minmax(0, 1fr)`, so a long name wraps and the
status pills drop under it. Any card that puts a name beside an amount
follows the same rule: the amount `white-space: nowrap`, the name
column allowed to shrink (`min-width: 0`) and wrap.

A period stepper never moves while you step. Its place must not depend
on anything that changes as the day changes (a Saved or Locked pill,
Lock ↔ Unlock). In a toolbar with things on both sides it sits in the
middle of a `minmax(0, 1fr) auto minmax(0, 1fr)` grid (the day book
toolbar from 78rem up, below); in a flush-right header the button
after it keeps one width for every label.

### Day books — one frame

The MSB daily book and the store daily book are the same kind of page
and wear the same frame, `components/DayBookChrome.tsx` (it replaced
the store daily book's own header, totals strip and "Back to the
month" button, and the copies inside `EditDailyBook.tsx`). Owner,
2026-11-22.

- `<DayToolbar>`: sticky; the trail on the left, the kit
  `PeriodStepper` (`arrowKeys`, `onCalendar` back
  to the month) with a `<DayStepLabel>` dead centre, and on the right
  `<OverShortReadout>`, one pill (Locked · when, else Saved · when) and
  `<LockButton>`. It stays on screen while a day loads.
  On the MSB daily book a number that is not an answer yet (the
  store's cash is not counted) passes `pending`: the reason under it,
  and no red. The Retail Daily book never passes it: its over / short
  is always green or red (owner, 2026-12-24), with a `note` under it
  ("Closing cash not typed yet") while it is not even and no closing
  cash is typed.
- `<ColumnHeader>`: one per column, sticky under the toolbar (not on a
  phone), a 3px stripe on top and the column's total in mono. Stripe
  tones: `accent` money in, `negative` money out (the only tone that
  also colours the total), `info` and `neutral` for columns that are
  neither.
- A day book with many plain lines (the store daily book) is a ledger:
  ONE card per column, the line's name on the left and its box on the
  right so a column's money boxes share one edge, groups set apart by
  a hairline. A group's heading is left out when it would only repeat
  the name of its one line. In a column narrower than 20rem (a
  container query, not the window) the name goes above the box.
- A box that saves when you leave it saves only if it was typed in,
  shows "Saved · time" in the toolbar, and an answer from the server
  never replaces a box that is being typed in. A save that fails
  never leaves "Saved" up: the pill turns to "Not saved" (warning), a
  toast says why, and the box goes again with the next save, whichever
  box that is for (2026-12-17).
- Opening a day writes nothing (invariant 17): a day nobody typed on
  shows empty and is saved by its first write. The page's own pull of
  the register's numbers stays quiet on success and, on failure, says
  so in the register strip ("Couldn't take the register's numbers —
  press Refresh"), still with no toast. The calendar button goes to
  the month of the day on screen.

### A figure from the register under a line

Where a machine reported a figure for a line a person can also type
(the store daily book's register day close), the machine's figure
sits under the box, right-aligned with it, in mono 0.75rem:
"Register $1,025.50". While the box still holds it: the accent colour
and a tick. Once the box differs: the negative colour, a "not equal"
mark and a "Use" button that takes the figure back. The mark is an
`<svg role="img">` with a name ("Matches the register." / "Different
from the register.") and the caption is the box's `aria-describedby`,
so the meaning never rests on colour. Every line the machine fills
shows its figure, "$0.00" when it sent nothing or 0 (then there is no
"Use": nothing to take back); a line it never fills (Opening balance,
Closing cash, a line of the store's own with no department on it)
shows no caption (owner, 2026-12-11). The server names those lines
(`register_day.lines`). No second column. An empty box always takes the register's figure, also
one a person empties; a number a person typed is never replaced, a 0
too (`MoneyInput` `zeroTyped` / `onZeroTyped` tell a 0 from an empty box)
(`api/Modules/StoreBook/CLAUDE.md`).

It is one component, `components/RegisterFigure.tsx`: the daily book
and the fuel book (gallons sold and the amount, "Register 512.375
gal") both render it, and the caller only places it. A new page with
a register figure under a typed box uses it, never its own caption.

### Bank vs daily book — reconciled status

Whether bank money is already in the daily book shows the same way
on both sides (BankSync `INVARIANTS.md` → "Matching"):

- **Bank page**, "Daily book" column: one `<Pill>` per row through
  the `PILL` map in `routes/BankMatching.tsx` — `Matched` / `Added
  from bank` = `accent` (on the books), `Check match` = `warning`
  (a person decides), `Not on books` / `Dismissed` = `neutral`.
  Never a second map, never a coloured row background.
- **Daily book**, any entry the bank has: the `<InBankPill>`
  (`accent` "In bank", the bank date in its tooltip) in the entry's
  note cell. An entry the bank hasn't seen shows nothing.
- **Daily book, a company's ACH pull** (Services box, each company
  row of the Money transfer and Money orders tabs): the
  `<AchDayPill>` beside the company name, tone from
  `ACH_STATUS_TONES` (`api/batches.ts`), the one map the ACH batches
  page uses too — "In bank <date>" = `accent`, "ACH to check" /
  "ACH changed" = `warning`, "ACH not in bank" = `negative`; nothing
  while the pull is not due. Display only: it never writes the day.
- **Same money twice**: typing an amount the bank feed already added
  to that box asks first in a `ConfirmDialog` ("Already here from
  the bank?", "Add anyway" / "Don't add") — never a silent add, never
  a block.
- **Each business has its own list of P&L names** (owner, 2026-12-30:
  two modules). Retail's is the Chart of accounts' **Expense categories**
  tab (`components/ExpenseCategories.tsx`): one card for Expenses, one
  for Other income, "+ Add category" over them, Edit and Delete on each
  row. **Retail has no Archive / Restore**: what is not wanted is deleted
  (its own box), and past amounts keep the name. A row that is always
  there says "Always in the list" and has no buttons.
- **Money services' one page for P&L categories: Setup → Categories**
  (`/account/categories`, `routes/Categories.tsx`; owner, 2026-12-16),
  there with money services on; at a shop its address opens the Expense
  categories tab.
  Income then Expenses, each one kit `<Table>`: the built-in lines
  ("Built in": Rename, Add sub-category, Hide / Show; never deleted)
  and the store's own ("Yours": Rename, Add sub-category, Archive
  confirmed / Restore), each followed by its sub-categories, indented.
  Every action saves at once in a popup or a click, so no page Save.
  On the Monthly P&L a line with sub-categories reads added up and
  opens with the kit `<Disclosure>` to each part and the line's own
  "other"; built-in lines of one group (Payroll) read the same way.
  What owners took out reads below net profit, never as an expense.
  Never a second categories page (Monthly P&L › Categories
  redirects here). "Add starting categories" is a popup of one kit
  `<Checkbox>` per kind of business (several may be ticked); the lists
  are the superadmin's, System → Starting categories (one kit
  `TabsBar` tab per kind).
- **A setup page starts with what is left to do** (Chart of accounts,
  `components/StoreBookSetupSteps.tsx`; owner, 2026-12-22: a
  first-time person of 70 must understand it). Numbered plain
  sentences, one button each, a tick when done; one line "Everything is
  set up" when nothing is left. Never a row of counters. A row or a
  form shows only the choice nearly everybody makes; the rest sits in
  a kit `<Disclosure>` that opens by itself while it is in use, and a
  value kept folded is never the reason a save fails without words
  outside the fold. Internal codes (`LOTTERY_SALES`) never show in a
  list, only in the form that edits them. No text on these pages is
  under 0.85rem.
- **Ready-made rows a store picks from** (Setup → Categories, Expense
  categories): the superadmin's list, a popup of kit
  `<Checkbox>` rows with one plain sentence each, nothing ticked
  beforehand, one it has already ticked and disabled ("Already
  added"), and the button says how many it adds.
- **Bank & rules: one page for every rule** (`/bank/rules`; owner,
  2026-12-18). On top, the bank's own rules: one kit `<Table>` row per
  rule with a kit `<Switch>` (on / off is the only choice a store
  has), the day they apply from and a link to Money services, where
  the bank is picked. Below, the store's own rules. Changing the bank
  in Money services is a `ConfirmDialog` with a kit `<DateInput>`:
  "Its rules apply from" (today by default). The banks themselves are
  the superadmin's, System → Banks: a kit `<Table>`, Add / Edit in a
  popup whose rules are a `<fieldset>` of rows (words, "MSB account
  only" `<Checkbox>`, Remove), Reset for an edited built-in bank,
  Delete for an added one, both confirmed.
- **Reconcile is an inbox** (owner, 2026-12-16: "simple for a new
  user"). Three tabs: `Needs you (N)` (the default, a plain
  `/bank-transactions` link opens it) · `Done (N)` · `Waiting for the
  bank (N)` (on the books, not in the bank yet), then `ACH batches`,
  the record of every batch (owner, 2026-12-23; for whoever has
  `batches.read`, in a store with money services); no `All` (search on
  Done finds any row). The kit `TabsBar` / `TabsButton` above the
  table, tab in the URL (`?tab=`). The server decides which rows still
  need a person with ONE rule, `reconcile.to_reconcile_clauses`, the
  same one the bell's bank item counts, so the tab count and the bell
  always agree. Never a second "to review" / "uncategorized only"
  toggle beside it.
  - **Needs you asks one question per row, with its answers on the
    row** ("What to do", `NextStep` in `components/ReconcileParts.tsx`):
    the reason in plain words, then one or two buttons — never a page
    to go to first. A row still opens (`<DataTable expandable>`) to
    its one panel.
  - **Done** keeps the category and the row's one answer ("What it
    is"); a row opens to undo it.
  - Search and filters are the table's own (§7 "Filters are built into
    the table"). **Sync leads the header**; the rarer tools (check again,
    possibly counted twice, dismiss before a date, bank rules,
    accounts) sit behind its "⋯" (`<RowActions>`). Money that may be
    counted twice also says so in one line over Needs you and on
    the Monthly P&L of that month (`PossibleDoublesNotice`, "Check
    now"): a total that may be wrong is never only in a menu.
  - **An ACH pull off the daily book** is answered on the row: up to
    the store's small difference (Settings → Money services, $5.00
    unless set; $0 = always ask) "Accept, $X to ACH differences"; the
    bank took more → "Daily book is missing a send?" with the days'
    links (a company never takes more than the money sent); the bank
    took less → "Company credit or bonus" or the days' links; always
    "Not this pull" (confirmed). Nothing is accepted by itself.
  - **A returned check** (money services on) asks "Which check is it?"
    (`<ReturnedCheckModal>`): one already typed, add it as a new one,
    or not a returned check. The check's own page shows its bank side.
  - **"Last time: X · Use it"** when the store tagged the same words
    before, and one button for every row shown that has one.
  - **Bank rows are answered here and nowhere else** (owner,
    2026-12-23): the Monthly P&L shows what each line is made of and
    links here, never a category picker or a "to review" tab.
  - **A transfer between the store's own accounts** is never asked:
    both sides pair by themselves and show in Done as "Transfer
    between your accounts", with the other side's account. A transfer
    with no other side asks what the money was for, with the same
    category picker as any row (BankSync INVARIANTS "Transfers").
- "Is this already in the daily book?" is the one review popup
  (`MatchReviewModal`); Unmatch and Dismiss confirm with
  `confirmTone="danger"`; Dismiss buttons carry
  `perm="bank_dismiss.update"`.

## 4. Formatting

| Value | Formatter (`lib/formatters.ts`, `lib/datetime.ts`) | Never |
|---|---|---|
| Money | `fmtMoney2` (or `fmtMoney` for whole-dollar KPIs) | `` `$${x.toFixed(2)}` `` (drops thousands separators), private clones, inline `toLocaleString` |
| Timestamp | `formatTimestamp` (audit trails, logs; names the zone), `formatDateTime` (feeds, "locked at"), `formatTime` (time of day) | `toLocaleString()` / `toLocaleTimeString()` inline |
| Date | `formatDate`; `formatShortDate` in charts, `formatDateCompact` in dense tables, `formatDayLabel` for a day heading — a stored day (`send_date`, `paid_on`) too, in a cell and in a sentence | `.slice(0, 10)` (wrong calendar date for US stores on UTC timestamps), `toLocaleDateString()`, printing the raw `2026-11-14` |
| Comparing an API timestamp | `parseTimestamp` (reads the server's offset-less UTC strings as UTC) | `new Date(row.created_at)` (reads them as local time: off by the UTC offset) |
| A `datetime-local` input | `utcToZonedInput` to prefill, `zonedInputToUtcIso` to send | `new Date(value).toISOString()` (the device's clock, not the store's) |
| Counts | `fmtNumber`; a count with its noun (list subtitles, "N results") through `tn("transfer.count", n, fmtNumber)` (§10) | bare `.toLocaleString()`, a hand-written `n === 1 ? "x" : "xs"` |
| Today / a day N ago / a month start as `YYYY-MM-DD` | `todayIso`, `daysAgoIso`, `monthStartIso` (the store's day); `storeNow()` for "this month / week" math; `toIsoDate` only for a Date built from calendar fields | `toISOString().slice(0, 10)` (the UTC day: tomorrow for a US store after ~7pm), `new Date()` for the current day or month, per-route `todayIso` copies |
| Month names | `monthName(month, "long" \| "short")`, `formatMonthYear()` | a per-route array |

**Every date and time renders in the store's timezone** (Settings →
General). The shell sets it once from session-status
(`DisplayTimezone` in `AppShell`); the helpers above read it, so a
page never fetches or passes a timezone. With none saved, the device's
zone is used. The server-side twin is `api.Core.Clock.local_today
(store.timezone)` — never `date.today()` in a store-scoped route.
**A time the cash register wrote is the exception** (owner, 2026-12-29):
a sale's time and a day close's period show as the register wrote them,
`formatTimestamp(r.ended_at, REGISTER_CLOCK)`, with no zone named after
them. A new store starts with its state's timezone.

`src/lib/sourceGuards.test.ts` fails on the banned patterns in
this table and on a hand-written API-error toast (use
`useApiErrorToast(err, "fallback")`).

## 5. Overlay & interaction behavior — headless primitives, never hand-rolled

Anything with open/close/dismiss/focus behavior is built on a
headless primitive INSIDE the kit — we style it; we never
re-implement outside-click, Escape handling, focus trapping, or
keyboard navigation ourselves (that's where a11y bugs breed):

| Behavior | Base | Kit surface |
|---|---|---|
| Modal / confirm | `@radix-ui/react-dialog` | `<Modal>` / `<ConfirmDialog>` |
| Bottom sheet (mobile row actions) | Radix Dialog | `<RowActions>` |
| A row's "⋯" menu (3+ actions, desktop) | `@radix-ui/react-dropdown-menu` | `<RowActions>` |
| Dropdown / popover menu | `@radix-ui/react-dropdown-menu` | `UserMenu` (pattern) |
| Tooltip | `@radix-ui/react-tooltip` | `<Tooltip>` / `<InfoTip>` |
| Command palette | `cmdk` | `CommandPalette`, opened by Ctrl / ⌘ K or the top bar's `SearchButton` ("Search pages", with the key cap; the magnifier alone on a phone) |
| Date picker | `react-day-picker` | `<DateInput>` / `<DateRangePicker>` (one calendar look: `ui/dayPicker.css`) |
| Type-ahead list under a field | `@radix-ui/react-popover` (portal) | `<SuggestList>` with `useSuggestKeys` (a sender's customers, an invoice's items) |
| Form boolean controls | **native `<input>`** (deliberate — best form-library + a11y compat; do NOT swap for Radix Switch/Checkbox) | `<Checkbox>` / `<Switch>` |

Anything that opens OVER the page (a calendar, a type-ahead list) renders
in a portal, never as an absolutely positioned child: a later card on
the form paints over a child, and a Modal body clips it (the date field
in #935, the sender's customer list on 2026-10-13).

Routes never import `@radix-ui/*` directly — they use the kit
component. Need a new overlay kind? Add the Radix-based primitive
to the kit first, styled with `--db-*` tokens and the `.ds-popover`
motion class, then use it.

### Open and close — one pattern, the caret on the left

Everything that opens in place (not over the page) looks and works
the same (owner, 2026-12-13; the owner picked the caret's side):

- **The caret** is the kit `<Caret>`, the only one in the app: it
  leads, on the LEFT of what it opens, points right when closed and
  down when open. Never a "+" / "−", a "Show / Hide" word button, a
  "Logs" menu item or a caret on the right.
- **A card that opens** (a group of reports, a module, a role) is
  `<Accordion>`. **A short section inside a card** (a rarely used or
  advanced control, "Need a new link?") is `<Disclosure>`: one muted
  line, the caret first, the body in the panel box.
- **A table row that opens** (a ticket's conversation, a day's
  deposits, a shift's history) is `<DataTable expandable={{ label,
  render }}>`: a narrow first column holds the caret button
  (`aria-expanded`, named by `label`), the panel spans the row below
  in the same surface as the open row, so the two read as one block,
  and several rows may be open at once. A row with its own job
  (`onRowClick` opens the record) keeps it, and only the caret opens
  the panel; a row with no job of its own opens from anywhere on it.
  On a phone card the caret stays first, at the card's top left.
- **A statement line made of several sources** is `<StatementTable>`
  with `parts` (the Retail P&L, "Rent" of the Daily book and of the
  bank): the line shows the sum and every source's pill, the caret opens
  the parts under it, and each part keeps its own button.
- All start closed unless the page has a reason (a search hit).
- Adding a thing still opens a popup (invariant 25): an Add form is
  never a disclosure.
- No `<details>` / `<summary>`, caret drawing or row-opening state
  outside the kit: `consistencyGuards.test.ts` "one open/close
  pattern" fails on it.
- **A figure read every day behind a disclosure** (the Daily book's
  card brands under Cards, owner 2026-12-16) is `<Disclosure
  prominent summary="Show card brands" summaryOpen="Hide card
  brands">`: the same caret first, but a full-size target (44 px,
  normal text, a border) and words that say what a click does now.
  The muted line stays for rarely used controls.

### Motion — small controls that settle

Owner, 2027-01-01, after trying them on a page: the switch, the New
button and the search move with a soft spring. Our own CSS, no library.

- **One set of speeds** (owner, 2027-01-01: "snappy, but also smooth",
  and the same across the board), all in `ui.css`: what opens takes
  `--ds-dur-slow` (220 ms), what closes `--ds-dur-base` (150 ms), a hover
  `--ds-dur-fast` (100 ms), all on `--ds-ease`, off at once and soft to
  stop. Only a small control that travels (switch, tabs) rides
  `--ds-spring` for `--ds-dur-spring` (320 ms). Never type a speed or a
  curve of your own; `consistencyGuards.test.ts` fails on one.
- **What opens also closes.** Nothing that opened may simply vanish: a
  Radix panel or menu has the class `ds-popover` (it unfolds from its
  button and folds back into it); a popup, a sheet and the page search
  have `ds-scrim` with `ref={leaves}` around `ds-rise` (`ds-sheet` from
  the bottom). The real thing is gone at once and a picture of it
  closes, so a save never waits for it and its words never change on
  the way out.
- **Solid, never see-through, while it unfolds or slides**: its words
  and the page's run into each other. Clip it or move it; only a popup in
  the middle of the screen fades.
- **A press beside an open menu or panel only closes it**; it does not
  also open the row under it (a menu does this itself; a popover over a
  page gets `<PressCatcher>`, never Radix `modal`, which puts a
  message's Undo out of reach).
- **The click counts at once.** Nothing waits for a picture to finish,
  and closing is quicker than opening.
- A colour never rides the spring (it runs past the end, into another
  colour); give it `--ds-ease`.
- Nothing on the page moves to make room: what opens lies over the page.
- The global `prefers-reduced-motion` rule switches all of it off.
- `<Switch>`: the thumb stretches as it crosses. It is painted from the
  input's own state, never from a prop.
- **Try it with a finger, not only a mouse.** A tap sends its click after
  the finger is up, to whatever lies there by then: what opens over its
  own button opens on the click for a finger (`<AddMenu>`). The browser
  tests (`tests/smoke/`) have a phone page for it.
- `<AddMenu items>` lies over its button, wherever the page put it: the
  button's place in the menu is measured, so it opens out of the button
  and closes back into it.
- `<AddMenu items>`: "+ New" that opens into its menu, for a page with
  MORE THAN ONE thing to add (the Dashboard). One thing stays a plain
  "+ Add ..." button, and `AddMenu` turns into it when a person may add
  only one. Never put a daily action only behind it: today's transfers
  keep their own "+ New transfer".
- Search grows out of its icon on a phone's top bar. A list's search box
  is always open.
- **Already in the kit, so a page does nothing for them** (owner,
  2027-01-01, "make more where necessary"): the green box of `<TabsBar>`
  slides to the open tab; `<Checkbox>` draws its tick; a `busy`
  `<Button>` shows a turning ring in place of its words, at the same
  size, after the first 200 ms; "Copied" and a saved message draw their
  tick; `<Modal>` grows out of the button that opened it (a phone keeps
  the sheet from the bottom); `<Accordion>` and `<Disclosure>` unfold;
  the bell rings ONCE when something new arrives; the sun turns into the
  moon.
- The same again for five more (owner, 2027-01-01, "Build them too"):
  the Filters panel unfolds from its button; a row deleted from a
  `<DataTable>` slides out and the ones below close the gap (give
  `rowKey` the record's id, never its place in the list); the period
  of a `<PeriodStepper>` comes in from the side of the arrow pressed;
  the box of a `<SegmentedControl>` slides like the tabs'; a `<Field>`
  that turns out missing on Save gives one nudge, never under the
  cursor.
- **Money does not move.** A total is simply the new total: on a books
  page a figure must be readable at once.
- This is the whole set. A new movement needs a reason a person would
  notice; if everything moves, nothing is seen.
- What is open or ticked when the page comes does not move. Only a press,
  or something new, does.

## 6. Reuse before you build — MANDATORY

**Before writing any component, hook, helper or CSS block, check
whether one already exists.** This is a gate, not a suggestion:
every duplicate is a second place to fix the same bug, and we have
already paid for that twice (see below).

The check, in order:

1. **`frontend/src/components/ui/index.tsx`** — the kit's export
   list is the inventory. Read it. It is short on purpose.
2. **`grep` for the concept**, not the name you'd have chosen.
   Looking for a calendar? `grep -rn "grid-template-columns:
   repeat(7"`. A money field? `grep -rn "MoneyInput"`. The thing
   you want often exists under a name you didn't guess.
3. **Look at the nearest existing page that does the same job.**
   Building a daily sheet? The MSB daily book already is one.
   Building a list with filters? Transfers is the reference.

**Two copies is the extraction threshold.** If you are about to
write something a second time, extract it first and move the
existing caller onto it in the SAME PR. Extracting for the new
page only, and leaving the old copy alone, doubles the maintenance
instead of halving it — the point is fewer implementations, not
more abstractions.

**When you extract, take the hard-won details with you.** A
component earns its keep by carrying the fixes that are easy to
forget: containment rules, accessibility labels, edge-case
handling. Put a comment on them saying *why* they exist, so the
next person doesn't "simplify" them away.

Known shared components, and what they own:

| Use this | Instead of |
|---|---|
| `MonthCalendar` + `MonthCalendarLegend` | a month grid, cell states, money/variance containment; a day's separate check mark (`check`: ✓ / ✗ + a word, both figures on hover and read out, never mixed into the over / short pill — the Daily book's "transactions match the register's sales", owner 2026-12-16; `note`: words in the pill's place while there is no figure yet, "Not counted", never a made-up red minus; `showZero`: an even day shows a green $0.00 — the Retail Daily book gives every day with a sheet its over / short, owner 2026-12-24) |
| `PeriodStepper` (+ `shiftMonth` / `addDaysIso` / `mondayOfIso` / `monthRangeIso` / `formatWeekRange` in `lib/datetime`) | a ← / label / → day, week or month bar, its "Previous month" labels, "Today" button, ← / → key handling, or your own month/week arithmetic |
| `useStoreSelection` | a hand-rolled "Select all / N of M selected" store picker |
| `ReportCenterPage` (`components/ReportCenter.tsx`) | a reports landing page with its own list fetch, scope message and load-error card — Reports is one page |
| `auditFilters()` (`components/auditFilters.ts`) | your own Target / Action filters for an `AuditTable` |
| `DeskNoStore` (`components/DeskPage.tsx`) | a check cashing page's own "sign in to a store" frame |
| `CheckPartyPicker` (`components/CheckPartyPicker.tsx`) | your own search-as-you-type to pick a check cashing customer or company |
| `CheckPartyList` (`components/CheckPartyList.tsx`) | a check cashing customer / company list page with its own status tabs, search and CSV wiring |
| `describeAppliedRule` (`lib/bankRules`) | your own "N tagged, N booked, N skipped (day locked)" toast text |
| `StatementTable` (`components/StatementTable.tsx`) | a profit and loss part: lines with a "From" pill, a note, an optional button, sums and the total — the Monthly P&L and the Retail P&L both render it |
| `BankCategoryCell` + `BankRuleFromRow` (`components/`) | a bank row's own category dropdown, "Change day" / locked-day recovery, double-count question ("Is it the same money as…") or "Make a rule" popup — the Reconcile page |
| `TransferForm` (`components/TransferForm.tsx`, schema + starting values in `lib/transferForm.ts`) | a new or edit money transfer page with its own fields, company / country lists, employee picker, payout / debit card rules or save flow — New transfer and Edit transfer both render it and keep only their title, trail and save call (they were two copies that drifted: Edit had no "(USD)" on the amounts and no roster error, New had no "(former)" employee) |
| `MoneyInput` | `<input type="number">` + your own cents parsing |
| `PartyNameInput` (`components/PartyNameInput.tsx`) | a plain text box for a returned check's company or customer — it suggests the names the store already used (a native `<datalist>`, never clipped) so the same party is typed the same way and the By company / By customer counts add up |
| `DataTable` (+ `useUrlFilterState({ pageSizeKey, defaultSort })`) | any list page's `<table>`, header row, loading / empty / error states, clickable `<tr onClick>`, sort buttons, or `<Pager>` wiring — see "Lists" in §7 |
| `DataTable` `exportCsv` (+ `csv` on columns, `lib/csv.ts`) | a page-local "Export CSV" button, a hand-built CSV string, `toFixed(2)` money or a `formatDate` cell in a file — see "Export" in §7 |
| `.ds-input-row` (kit class, `ui.css`; `--end` when the field has a label above it) | an inline `style={{ display: "flex" }}` row of a field and its button ("Detect from address", "Link store") — it never wrapped, so on a phone the button left the card |
| `pageOf` / `sortRows` (`lib/pagination`) | slicing or sorting a whole list in the browser by hand |
| `Table`, `TableStates` | small tables inside a form or box (receipt lines, the daily-book boxes) — not list pages |
| `PermissionMatrixTable` | a per-route permission grid. `grouped` draws one card per part of the store (MSB, Retail, Money, Store, then the platform staff groups), each with its own header row, its "N of M on" count and columns that line up card to card (owner, 2026-12-04); never section rows inside one long table |
| `STORE_MODULE_GROUPS` / `storeModuleOf` (`lib/storeModules.ts`) | a second list of which permission area or module belongs where. A store's work has four parts, the way its sidebar groups it: MSB, Retail, Money (the bank, used by both, and the Monthly P&L) and Store (people, settings, reports). Every permission grid's sections and the superadmin store page's Modules tab (one tile per module, in an accordion per part) read this one table; a new area or flag joins a part here, and one no part names shows under Store (owner, 2026-12-04) |
| `RolePill` (`components/RolePill.tsx`), `roleLabel` (`api/roles.ts`) | `<Pill tone={roleTone(r)}>{r}</Pill>` (it printed "admin" in lower case), a page-local `{ admin: "Admin", … }` map or an inline role-name ternary |
| `RowActions` | inline row buttons (it handles the mobile sheet). One or two actions show inline; three or more keep the first non-destructive one as a button and put the rest behind "⋯" (`ROW_ACTIONS_OVERFLOW_AT`), destructive ones last in red under a line (owner, 2026-12-09: four buttons on every row read as noise). Tests reach any of them with `clickRowAction` (`src/test/rowActions.ts`) |
| `TabsBar` / `TabsLink` / `TabsButton` | a hand-built tab strip, or a number typed into a tab's word: `count` says how many rows are behind it, amber with `todo` while they wait for somebody |
| `ConfirmDialog` | `window.confirm` |
| `ConfirmDelete` | a page's own "Delete this …?" dialog, its busy flag, toast and error. `item` is the row waiting for a yes; a refusal ("2 packs are still in the store") shows inside the dialog, where the person is looking (owner's rule, one Delete everywhere, 2026-12-25) |
| `ModalActions` | a `.modalActions` CSS class or an inline right-aligned button row inside a popup |
| `PageCrumbs` (`components/PageCrumbs.tsx`) | a hand-typed `<Breadcrumbs crumbs={[…]}>` trail, or a page's own Back link |
| `SearchInput` (`components/ui/SearchInput.tsx`; `FilterBar` draws it) | an `<Input type="search">` of a page or popup: the magnifier, the name for a screen reader and Enter that sends nothing |
| `FilterBar` (`components/ui/FilterBar.tsx`; a `<DataTable>` draws it from its own props) | a page's own row of search and filters |
| `tn("key", n, fmtNumber)` (`i18n`) | `` `${n.toLocaleString()} ${n === 1 ? "x" : "xs"}` `` |
| `useUnsavedGuard` / `useDirtyBaseline` + `<FormActions guard>` | your own `beforeunload`, "Unsaved changes" label, leave-confirm dialog, baseline-vs-draft compare, or save bar — see "Unsaved changes" in §2 |
| `CrossIcon` (kit) | a page's own ✕ drawing (the bell's list, the calendar's popup and an invoice line had three) |
| `CountBadge` (kit) | a page-local red count circle, an `UnreadBadge`, or a badge that sits in the flow and widens its button — it is drawn on top of its parent so the control never changes size, hides at 0 and caps at `max` ("99+", "9+") |
| `NotificationBell` (`components/NotificationBell.tsx`) + `BELL_ITEMS` (`lib/bellItems.ts`) | a new top-bar banner, chip or badge that tells someone there is work to do — add a bell item instead (§11) |
| `toast({ …, action: { label: "Undo", onClick } })` | a hand-built "Undo" link inside a toast message |
| `useApiErrorToast` | `toast({ message: err instanceof ApiError ? … , tone: "error" })` |
| `*_STATUS_TONES` in `api/` (`BATCH_`, `TRANSFER_`, `RETURN_CHECK_`, `TICKET_`) | a per-route status → tone map |
| `fmtMoney2` / `formatDate` / `formatTimestamp` | `toFixed(2)`, `.slice(0, 10)`, `toLocaleDateString()` |
| `AddMenu` | a page's own menu behind an add button, or a row of add buttons beside a title |
| `Modal`, `Tooltip`, `Switch`, `Checkbox`, `Pill` | hand-rolled equivalents (a page's own rounded `.statusPill` / `.chip` / `.tag` class) |
| `.ds-table-scroll` (`ui.css`), kit `<Table>` | a page's `tableWrap` / `scroll` class, an inline `overflowX: "auto"` div, a global `table { display: block }` |
| `Accordion` (kit) | a page's own `<details>` + `<summary>` card with its caret, hover and open animation (the Reports center categories, the superadmin store page's modules, roles and people). Its header holds only text and pills: a button inside `<summary>` would toggle it too, so actions go at the top of the body |
| `KpiCard` / `KpiGrid` (`colorValue` to paint a signal figure in its tone) | a page-local stat tile, `StatRow`, or `.kpi*` / `.summaryTile` CSS |
| `CopyField` / `CopyButton` | a read-only `<input>` + Copy button with its own `navigator.clipboard.writeText` (it owns the execCommand fallback, the "Copied" flash and the failure toast) |
| `Barcode` (kit; encoder `lib/code128`) | a page-drawn barcode, or an image from a barcode service, for a code someone scans into another program (DineroBook Manager's connect code) — Code 128, dark on `--db-paper` in both themes, with its quiet zone |
| `AuditTable` (`who="store"` for one person's cross-store feed) | a per-page audit `<table>` of When / Actor / Action / Target / Details |
| `BreakdownPills` | a "Cash $X · Check $Y" line, or per-card part chips |
| `DailyBookTile` / `BoxTabs` (daily book) | a hand-built box button or a tab strip with its own "Label · $X" + tip row |

The same rule applies on the backend: a Service that two modules
need lives in `api/Core/` or the owning module's `Services/`, not
copy-pasted. `PLAN_CATALOG` exists because plan prices had been
duplicated into three modules and two had silently drifted.

**Cautionary tale, so this isn't abstract.** The Store Daily Book
shipped with its own month calendar — the same grid maths, the
same cell states, and a hand-copied version of the containment
rules that fix a real overflow bug. It also used raw number inputs
instead of `MoneyInput`. Consolidating took 933 lines across two
implementations down to 843 across one, and cut one page's
stylesheet from 137 lines to 12. None of that work would have been
needed if the kit had been checked first.

## 7. Layout & styling (recap — details in CLAUDE.md)

- Kit primitives first; page-specific leftovers in a co-located
  `<Route>.module.css`. No bottom-of-file `CSSProperties` constants,
  no large inline `style={{…}}` blocks.
- A link nobody styled is the accent (`:where(a)` in `styles.css`),
  never the browser's blue / purple. Two cards in one form are spaced
  by the form (`className="ds-form"`), two `<Section>`s in one card
  get a hairline between them, and a `<SectionTitle>` that opens a
  card has its own space under it — never a hand-added margin.
- No colour literal anywhere in `frontend/src` — no hex, no `rgb()`,
  no `var(--db-x, #fallback)`. Every colour is a `--db-*` token from
  `static/design-tokens.css` (or `tokens.*` in TSX). A colour you
  need that is not there gets a token, with its light-mode value in
  the `[data-theme="light"]` block, or is listed there as
  theme-fixed (brand mark, referral gold, paper) with a reason.
  Shadows, scrims and the sticky top-bar glass are tokens too
  (`--db-shadow-pop`, `--db-shadow-modal`, `--db-scrim`,
  `--db-nav-glass`). `tests/test_theme_tokens.py` fails on a
  literal, a fallback, an undeclared variable, a colour token with
  no light value, or a stylesheet under `static/` that no page
  links.
- **Text can be read** (owner, 2027-01-01). Every accent and state
  colour is 4.5:1 or better as text, on the page, on a card and on its
  own tint, in both themes; `tests/test_theme_tokens.py` measures the
  tokens, so a new colour goes in its list. No text is under `0.7rem`.
  Buttons, fields and `<code>` take our fonts from `styles.css`.
- **One height in a row.** A control beside a field is the default
  button size (2.5rem); beside small buttons a `<Select>` takes
  `className="ds-input--sm"`. Everything in the top bar is 2.25rem tall.
  A small control gets a finger-sized area on a touch screen without
  growing on the page (`ui.css`, `pointer: coarse`).
- **One space between a page's blocks**, from `PageShell`; a page does
  not pass `gap`. Only the two day books, where the whole day should
  fit, are tighter. On a phone the buttons of a `PageHeader` start
  under the title, at its left edge, on every page.
- Tables: kit `<Table>`; the permission matrix uses the shared
  matrix component, not a per-route copy. **A table always fills its
  card**: it stays a real table at `width: 100%` and, when it is wider
  than a phone, scrolls sideways inside the ONE shared box,
  `.ds-table-scroll` (`ui.css`). The kit `<Table>` brings it; a
  hand-built `<table>` (a print sheet, a form grid) sits directly in
  `<div className="ds-table-scroll">`. Never a global
  `table { display: block }` (it shrank every table's rows to their
  content on phones, so the dashboard's two-column "By period" table of then
  left half its card empty, 2026-12-01), never a page's own
  `tableWrap` / `scroll` class or an inline `overflowX: "auto"`, and
  never a second scroller around a kit `<Table>`.
  `lib/consistencyGuards.test.ts` fails on each of these. A `<Table>` cell left bare
  still gets the kit padding, edge and header type (`:where()` rules
  in `Table.module.css`), so `thStyle` / `tdStyle` are for overriding,
  not for making a table readable.
- **Auto-fit grids fit a phone.** A grid of cards that wraps by
  itself (`repeat(auto-fit | auto-fill, minmax(X, 1fr))`, and the kit
  `<KpiGrid>`) always caps the column at the room it has:
  `minmax(min(X, 100%), 1fr)`. A bare `minmax(360px, 1fr)` on a 360px
  phone made the dashboard's Recent transfers card wider than the
  screen (2026-12-01). `lib/consistencyGuards.test.ts` fails on a
  bare one.
- **Mono and muted text.** Money, dates, IDs and codes are
  `className="ds-mono"`; secondary words are `className="ds-muted"`
  (both `ui.css`). Never a page's own one-line `.mono` / `.muted` /
  `.dash` class: thirty-three were removed 2026-12-01. A class that
  also sets a size, a margin or wrapping may stay.
- **A card's title is `<SectionTitle>`** (or `<Section title>`), never
  a page's own `<h2 className={styles.x}>`: eleven pages had their own
  heading class in four sizes, two in capitals (removed 2026-12-01).
  Guarded in `lib/consistencyGuards.test.ts`.
- **A card with a title and a button** ("Recent transfers · View
  all") is `<Card><Section title actions>`, never a hand-styled
  `<header>`: the kit header wraps the button under the title when
  the card is narrow.
- **Lists.** Every list page is a `<DataTable>`, so every list in
  the app behaves the same:
  - **Row count, always.** `page={{ page, totalPages, total, onPage,
    perPage, onPerPage }}` renders the shared `<Pager>`: "Showing
    a–b of N" even on one page, Prev / Next only when there is more
    than one, and the 25 / 50 / 100 rows-per-page picker once the
    list is longer than 25.
  - **Paging state in the URL.** `useUrlFilterState(defaults,
    { pageSizeKey: "<list>" })` keeps `page` (and filters) in the URL
    and remembers rows per page per list (`db.page_size.<list>` in
    local storage, guarded). Changing filters or rows per page goes
    back to page 1. Never keep the page in `useState`.
  - **Never "nothing here" over a list that has rows.** When the last
    row of the last page is deleted, paid or verified, or an old link
    names a page that is gone, `<DataTable>` goes back to the last page
    there is. The list page does nothing for it.
  - **What was typed stays typed.** The search waits 300 ms; a filter,
    a tab, a sort or a link of the same list pressed before that takes
    the words along. One letter alone searches nothing but stays in its
    box until something else opens (a receipt, Back), and the list stays
    on the page it is on: only a search that is different starts at
    page 1. A page that asks
    "is somebody typing?" does not count it. A tab that is a list of
    its own (Price book) starts with an empty box. `useUrlFilterState`
    does all of it; a page adds no timer of its own.
  - **Sort on the server.** A column with `sortKey` becomes a sort
    button (`aria-sort`, flips on a second click, `sortFirst: "desc"`
    for dates and money). `defaultSort` puts `sort` / `dir` in the
    URL; the endpoint takes them and maps the slug through a
    whitelist with `api.Core.Sorting.order_by_slug` (unknown slug =
    the default order, `dir` validated by `SORT_DIR_PATTERN`). A
    list the server sends whole for other reasons (a store's
    employees, read by pickers too) sorts and pages with `sortRows`
    / `pageOf` instead, and searches with `searchRows`.
  - **Search is part of the table** (owner, 2027-01-01: "we should have
    all basics on the shared table"). Every list can be searched:
    - *A list the browser holds whole* (no `page`, no totals row): the
      table does it. A page asks for nothing; the box is there once the
      list has more than 5 rows (`SHORT_LIST`), and finds what the rows
      show: every word typed, in any column, accents and capitals
      aside. A cell whose words a component writes gives them in
      `words` (or has a `csv` value). `sortBy` on a column adds its
      sort button, done here too; the page's order stays until one is
      pressed. An `exportCsv` with `allRows` saves what is on screen.
      A list whose rows open another page passes
      `controls={useUrlFilterState({ q: "" })}`, so Back finds it as it
      was. A list that keeps an order that means something (a category
      and its sub-categories) has no `sortBy`.
    - *A list its server pages* passes `search` (what the box looks
      through) with its `controls`, and the endpoint takes `q`.
    - `search={false}` only for a form drawn as a table, a list opened
      inside a row, or one the page's own box already searches. The
      guard in `consistencyGuards.test.ts` names each of them.
  - **Money stays on one line.** A column with `align: "right"`
    (money, counts) never wraps on a desktop table: "$18,003.00"
    broke into "$18,003" / ".00". The table scrolls inside its box
    instead; phone cards may wrap again.
  - **Paged endpoints stay backwards compatible.** Adding paging to
    an endpoint other pages already read: `page` optional — no
    `page`, every row plus `total`; with it, the `api.Core.Pagination`
    envelope. Feeds merged from two tables page with
    `paginate_merged`, never "newest 500 then slice".
  - **Rows open by keyboard.** `onRowClick` + `rowLabel` make the row
    a button (Enter / Space). A button or link inside the row keeps
    its own job. `expandedRow` opens a panel under the row (a
    ticket's conversation). Only give a row `onRowClick` when the
    viewer may open what it leads to.
  - **Opening a row — one way everywhere** (owner, 2026-12-03: Add,
    Edit, View and Delete must work the same in every module, for
    every role). A row that has a page or a popup of its own opens it
    when the row is clicked (`onRowClick`, `rowLabel` "Open {name}"):
    a store, an employee, a returned check, a batch, an invoice. Never
    also a "View" / "Edit" link column or an "Edit" item in the row's
    menu for the same thing (two exceptions, so a first-time user sees
    a finished answer is not final: Departments' **Change** button,
    asked for by the owner, 2026-12-23, and the Expenses tab's **Edit**,
    in the picture he approved, 2026-12-30). `<RowActions>` holds only the OTHER jobs
    on that row (Manage access, Enable / Disable, Delete),
    and its column header is blank, never "Actions". Add sits in the
    page header as one primary button and opens the popup or page;
    Delete is always a `RowActions` item with `tone: "danger"`, its
    Delete box as `perm` and a `<ConfirmDelete>`. Every list of records is a `<DataTable>`, short ones
    too (fuel grades, bank rules with their up / down order, rule
    templates, roles, staff and staff roles moved off hand-made card
    lists on 2026-12-03),
    so every row opens the same way. A list where only some records
    have a popup passes `rowOpens`; the other rows are plain, never a
    row that looks clickable and does nothing. A Delete that a record
    cannot have (a line something uses) is not just left out: the
    page's intro says why, once, never the same note on every row.
    A create form never sits open on the list page
    or drops open above it (Announcements, Feature flags and Support
    tickets had one until 2026-12-03): the Add button opens a popup.
  - **A count opens its list** (audit 2026-12-17, the platform
    dashboard). A `<KpiCard>` that counts records the app lists takes
    `to`: the whole tile is the link to that list, already narrowed to
    what it counts (`/superadmin/stores?plan=trial`), shown only to
    whoever may open the list (`canAccess`; anyone else gets the plain
    tile). The list reads that filter from the URL through
    `useUrlFilterState`, so the tile and the list's filter say the same
    words. A tile that is a figure, not a count of rows, stays plain.
  - **Pinned header, phone cards.** The header stays put while the
    list scrolls; under 36rem each row becomes a card of
    "label  value" lines (`label` on a column whose header is not
    plain text, `""` to hide it). Do not wrap a DataTable in an
    `overflowX: auto` div.
  - **Export.** A list whose rows someone would take to a
    spreadsheet or an accountant gets `exportCsv` — never a page's
    own CSV button. Give each data column a `csv` value (money as
    `csvMoney`, dates as `csvTimestamp` / `csvDate`, words for
    pills), `extraColumns` for parts a cell packs together (a
    transfer's fee and tax behind its total), and either
    `fetchPage` (the SAME request the list makes, from a shared
    `fetchXPage` in `api/`) or `allRows` (a list the browser holds
    whole, sorted, before `pageOf`). The kit then puts "Export CSV"
    above the table and writes every row the current search,
    filters and sort match — not just the page on screen — in the
    store's timezone, headed in the person's language, UTF-8 with
    a BOM, formulas defused, capped at 10,000 rows with a "narrow
    the list" toast. The button needs `reports.read` (the Data
    export page's right) unless the list names its own `perm`.
    Action-only lists (sessions, discounts, passkeys) and the
    customer directory (its own server export, `customers.update`)
    have none. Server CSVs defuse formulas the same way
    (`api/Core/Csv.py` `safe_cell`).
  - **Report drilldowns — one screen.** Every report drilldown, the
    store's, the owner's and the platform's BI reports alike, is
    `components/ReportDrilldown.tsx` on the kit `<DataTable>`: the
    title and trail, Print (and the BI page's Chart / Table / Both
    `SegmentedControl`) in the header, the KPI tiles, then the table
    with the dates (`<DateRangePicker>` in `tools`), the row count
    and Export CSV in its own filter row. A report page hands `ReportDrilldown` its keys; the BI page
    fills `ReportDrilldownFrame` from its own endpoint; both share the
    period through `useReportPeriod` (`from` / `to` in the URL). The
    CSV stays the server's file (`/api/v2/…/<slug>.csv` with the same
    period and stores), downloaded by a kit `Button` in
    `actions` — `exportCsv` writes the table's own columns
    and is not used here. Never a second drilldown, a raw `<table>`
    or a page-local filter row for a report (owner, 2026-12-03).
    A row that adds up lines (a day of Check deposits or Daily
    drops) opens to them through `rowDetails`, the kit
    `<DataTable expandable>` (§5 "Open and close"), and the lines are
    an `<InfoList>` (`ReportDayEntries`, amounts as `InfoRow money`)
    in the table's full-width panel, on a phone card too. The CSV
    then lists each row followed by its lines (owner, 2026-12-12).
  - **Filters are built into the table** (owner, 2026-12-30: they took
    "an insane amount of space"). A list hands its `<DataTable>` its
    `controls` (`useUrlFilterState`, or `useLocalFilters` in a popup or
    a tab), `search` (the box's placeholder), `filters` and `actions`;
    the table draws ONE row on its own head: search, one **Filters**
    button, then `tools` (a date range every reader changes, on a
    report), the count and Export CSV on the right. The button opens a
    panel with every filter; each applies at once. A filter that is on
    shows under the row as a tag ("Status: Sent") that takes it off,
    and more than one adds "Clear all". A filter is a pick (`any` names
    "all"), an on / off tick (`type: "tick"`) or a from / to
    (`type: "dates"`). Nothing on = one row, nothing more. The row
    stays while the list loads or is empty. A list with no table, or a
    bar over KPI tiles (Transactions, Item movement), draws the same
    `<FilterBar>` itself. Never a page's own filter row, a visible
    label over a filter, "More filters", a Clear button of its own or
    filters in the page header. Tests use `openFilters()` /
    `pickFilter()` (`src/test/filters.ts`).
  - **The page header** keeps its actions on the title's row: the title
    takes the spare room and a long subtitle wraps inside it. A page's
    own buttons ("Add team member", "+ New transfer") go in
    `PageHeader actions`, never in a row of their own under it, all in
    the one default size (never `size="sm"`; a `<RowActions>` there is
    `size="md"`), and a button that adds
    starts with a plus ("+ Add bank").
  - **A day or a moment** in a list is `kind: "date"` on its column,
    with `render: (r) => formatDate(r.day)`: one look and one line in
    every list, never a page's own styled span.
  - **An empty list's title** has no full stop; the sentence under it
    has one. It says what is true with nothing searched ("No tickets
    yet"). While its own search or a filter is on, `<DataTable>` says
    "Nothing matches" by itself, the same words in every list: a page
    never asks which one it is. `noMatchTitle` is only for a filter
    whose empty answer is news ("Nothing is running low").
  - **An empty list that says what to add shows the button**
    (`emptyCta`), never "click the button above".
  - **A day written by the server** is `day_label()`
    (`api/Core/Clock.py`): "Jan 1, 2027", never "Jan 01".
  - **Every box counts its padding in its width** (`border-box` for
    everything, `styles.css`): never `box-sizing: content-box`, and no
    rule needs to say `border-box` again. Tabs over a card's content
    keep the kit's space under them (`.ds-tabs`), never a page's margin.
  - **Import.** A file from another system (a Modisoft price book
    or department list) takes two steps: a **check** that writes
    nothing and shows what would happen (new, updated, already up
    to date, skipped and why, the lines it could not read), then
    **Import**. The server reads an .xlsx through `api/Core/Xlsx.py`
    and finds columns by name, never by position, so a store's
    re-ordered export still works; a re-import never doubles a row.
    A value that needs a person's decision (a department whose name
    does not say what it is) is marked in
    the check's review table and decided there, before anything is
    saved — never stored as a guess to fix afterwards. Examples:
    `routes/ModisoftImportModal.tsx`,
    `components/DepartmentImportModal.tsx`.
  - **Every list is a DataTable**, including a short one inside a
    settings page (referrals, sign-in sessions, invite codes) or
    one table per group (Payroll's per-person shifts, with the
    change log as `expandedRow`). Only a table that is part of a
    form or a report layout (daily book boxes, P&L lines, the
    permission grid, receipts) keeps the bare `<Table>`.
  - **Register receipts — one renderer, beside the list.** A register
    transaction is drawn by ONE component, `components/Receipt.tsx`
    (researched 2026-11-20 against the owner's other back offices,
    Cronysoft's receipts and Modisoft's item report): ink on white
    in both themes (`--db-paper-*`), like the till slip — the store,
    the time, transaction number, register and cashier (by the name the store
    gave the number, `cashierLabel`), every line with its UPC
    and department, the regular price in `--db-paper-flag` when the
    register sold below it, voided lines struck through in
    `--db-paper-void` at the price they rang and never added, a
    line's promotion ("Promotion -$2.98 (manager promotion)") and
    keyed price ("Price changed from $3.49 to $2.99") on rows of their
    own under it, in plain words at the line's own size (already
    inside the amount, never taken off again), then the totals and
    how it was paid (`tenderLabel`: a card with its brand, "Credit
    card · AMEX"; a `loyaltyOffer` as the program's reward, "Loyalty
    reward (Cartzie)"). A no-sale or a
    register open / close prints what happened instead of lines.
    Both Transactions views (Receipts, and Items — every line sold,
    Modisoft's item report) open it BESIDE the list: `<ReceiptSplit>`
    with `useOpenReceipt()` (`lib/useOpenReceipt.ts`) — the chosen
    transaction's rows marked, its id in the URL as `transaction` so the list
    keeps its page and a link reopens it; on a window narrower than
    1100px a row opens the transaction's own page, which draws the same
    receipt with its register facts beside it. The transaction number in
    a row is plain text (the row opens it). A transaction keeps its id
    when its day is booked, but a file sent again whole can replace what
    a cut off one had, so a link
    that finds nothing (404) says the transaction was re-read and leads
    back to the list (`isGone`), never a Retry; the page's "Back to
    transactions" returns to the list as it was left
    (§7b "Going back"). A transaction is listed the moment the
    register sends it, under its own date and time, whatever the day
    close does; while the range reaches today the list asks again every
    30 seconds by itself (`comesIn`, `api/posimport.ts`).
    The kinds a manager hunts for (refunds, voided transactions, transactions
    with a voided item, drawer opens with no sale) are tabs with
    their counts over the list, the bank page's pattern. Never a
    second receipt layout or a page's own receipt table.
- A permission that is one on/off switch rather than an area (e.g.
  "Lock / unlock days") is a single-switch resource: listed in
  `RESOURCE_ACTIONS` (`lib/permissions.ts`) and the server's
  `RBAC_RESOURCE_ACTIONS`, it renders one box in the grid and never
  implies View. Don't model a switch as a whole create/view/edit/
  delete row.
- Access is managed by ROLE, on People → Roles & access
  (`/team/roles`). A person's login form picks a role and shows a
  one-line summary; the resources × actions grid renders there only
  for "Custom for this person only". Never put a role's full grid
  back on a per-person page: it grows a row with every area.
- Steppers (prev/next day/month) and other widgets used by 2+ routes
  get extracted to the kit — two copies is the threshold.

## 7a. Logged-out pages — one chrome

Every page a person sees before signing in (sign-in, per-store
sign-in, 2FA verify / recover / enrol, sign-up,
forgot / reset password) renders inside `AuthChrome`
(`frontend/src/components/AuthChrome.tsx`) and takes its layout
from `routes/auth.module.css`. That is the whole standard:

- **No page-local shell.** Not a split-screen variant, not an
  inline `<style>` block, not a second stylesheet with its own
  breakpoints. There used to be three shells; the one that was
  not this file is the one that overflowed on phones.
- **Card contents are kit primitives** (`Field`, `Input`, `Button`,
  `Alert`, `Pill`) inside `styles.stack`. Headings use
  `cardTitle` / `cardSub`; secondary links use `centerRow`; the
  footer uses `footer` / `copyright`.
- **Phones are the first target.** The card top-aligns under 600px
  so the keyboard does not shove it around, inputs are 16px on
  narrow viewports so iOS does not zoom, and everything under
  `.page` is border-box. When you touch this chrome, load the
  built SPA at 390px wide and check `document.documentElement.
  scrollWidth === clientWidth` before you call it done.
- **The home page is sign-in first, then pictures, with few words**
  (owner, 2026-12-23: "less text ... we need minimal home page"). The
  form comes first in the markup and stays in view at the top; beside
  it `LoginShowcase` (two lines and `StoreScene`, the store that lights
  up part by part), under it `HomeSections` (three pictures with a
  one-line caption each, and the price). Nothing else is added there:
  a new thing to say goes on `/features` (`SiteSections`), which opens
  for someone signed in too. No testimonials, invented numbers or
  uptime badges.
- **Things that move by themselves use `useRotation`:** they wait under
  the pointer or keyboard, stop once someone picks, never move for
  reduced motion, and never change the height of the page.
- **One top bar, `SiteNav`,** on every page before sign-in.
- **Say only what the product does today, for every kind of store.**
  The module list is `PRODUCT_GROUPS` (`lib/productFeatures.ts`); a
  module that is an opt-in switch carries `onRequest`. The example
  days (`lib/exampleDays.ts`) use the daily books' own line names and
  their totals are worked out, never typed. Prices come from the
  server. A new module, or a change in what a plan holds, updates
  these lists in the same PR, in English and Spanish.
- **What is under the form can never cost someone their sign-in:** it
  is part of the page's own bundle (a lazy piece that fails reloads the
  page) and sits in a `RouteErrorBoundary` with `fallback={null}`.

## 7b. Names, the trail and wording — one name per page

Set by the 2026-10-21 consistency sweep; `src/lib/consistencyGuards.test.ts`
fails on each rule below.

- **Sentence case everywhere.** Page titles, sidebar sections and
  items, buttons, field labels, table headers, KPI labels, report
  cards and report columns: only the first word and proper nouns
  (MSB, ACH, P&L, TV, Intermex, Stripe…) start with a capital —
  "Edit employee", "Bank accounts", "Total sent", never "Edit
  Employee". The server's report card names
  (`api/Modules/Reports/Services/categories.py`) follow the same
  rule (`test_every_report_card_label_is_sentence_case`).
- **One name per page.** A page in the sidebar is titled exactly its
  sidebar label (`NAV` in `components/navConfig.tsx`), and a report
  page is titled exactly its card in the report center. Renaming a
  page means renaming the sidebar item (or card) in the same change.
  The guard checks every sidebar item against its page's title.
- **The trail comes from the sidebar.** Every page under the shell
  renders `<PageCrumbs />` above its `PageHeader` (dashboards, hubs
  and the subscribe flow excepted). Its first crumbs are the
  sidebar section (linked to its hub) and the sidebar item, never
  typed by hand:
  - a sidebar page: `<PageCrumbs />`;
  - a page under one (`/transfers/12`): `<PageCrumbs current="Transfer #12" />`;
  - a page the sidebar does not list: `<PageCrumbs under="/transfers"
    via={[{ label: "Transfer #12", to: "/transfers/12" }]} current="Edit" />`.

  Never a page's own "← Back to …" link: `PageCrumbs` draws it.
- **Going back lands where the person left** (owner, 2026-12-30). A
  page opened from another starts its trail with "← Back to
  Transfers": the page they came from, with its search, filters, sort
  and page number, scrolled to the row they opened, which is marked for
  a moment. The trail's links do the same. It is all in
  `lib/places.ts` (kept per person, store and browser tab), fed by
  `<PlacesHost>`; a page adds nothing. Three things a page must do:
  a Cancel, or a delete, that returns to a list goes to
  `leftAt("/transfers")`, never the plain path; a page many places open
  returns with `cameFrom(…)`; a list keeps its state in the URL
  (`useUrlFilterState`), or there is nothing to come back to. The
  sidebar always starts fresh, tabs of one page are not steps (a tab with
  its own address says `<PageCrumbs tab …>`: no Back to its own page), and a
  form that made a record is skipped. A day book has its own way back
  to the calendar (`back={false}`).
- **Loading and failing.** A page that loads, could not load, or that
  this login or link cannot open is `<PageState title=… current=…>`
  (`components/PageState.tsx`): the page's own trail, way back, title
  and width, over a grey outline or the kit's `<ErrorState>` /
  `<EmptyState>`. Nothing jumps when the page arrives and nobody is
  left on a red box with no way out (owner, 2027-01-01). Never a bare
  `<PageShell>` around a `<Loading />`. The MSB daily book keeps its own.
- **One name per role.** A built-in role is named by `roleLabel()`
  (`api/roles.ts`) and shown as `<RolePill>` on every screen — "Admin", "Employee",
  "Accountant", "Superadmin", "Staff"; there is no support role (those
  logins are staff, owner 2026-12-05) and no owner role (a
  store's owner is an Admin, owner 2026-12-04); never a page-local map. A store admin is
  "Admin", never "Super Admin" (owner, 2026-10-21) — "Superadmin" is
  only the platform role.
- **Wording.** "Sign in" / "Sign out", never "Log in" / "Log out". The
  page's create button reads "+ New <thing>" (a record you start) or
  "+ Add <thing>" (something you put on a list), and the submit
  button inside the form says what it does ("Create rule", "Add
  invoice", "Save changes"). In Retail it is always "+ Add <thing>"
  (below).
- **The phone top bar never widens the page.** The shell's single
  column is `minmax(0, 1fr)`; in the top bar only the store name
  shrinks (with an ellipsis) and the referral badge drops to its
  icon. Anything added to the bar must fit a 360px screen beside
  the menu button, the store name, the trial chip, the theme
  toggle and the avatar.

### Retail — one way on every page

The owner (2026-12-28): "pure retail k module mein consistency nahi ha
naah UI/UX ki naah naming convention ki, kahi per barcode kahi per upc
kahi per scan code". Every Retail page (the Retail group of the sidebar,
Departments and Chart of accounts) does the same thing in the same way;
`src/lib/retailConsistency.test.ts` fails on each rule it can read.

| The thing | The one way |
|---|---|
| The number under the bars | **UPC**, in both languages: labels, columns, messages, the server's sentences, imports, exports. Never "scan code", "barcode", "PLU" or "code" on a Retail screen. "Scan" stays as the act |
| Finding an item | `<FindItem>` / `<ScanBox>`, labelled "Scan an item, or type its UPC or name", with the same list under it. It only finds; an item's own number is the "UPC" box of its form, first in "Item details", with Copy. Its list opens for what a person types, never for a UPC the page puts back beside a message |
| Adding | the button is "+ Add <thing>" ("+ Agregar ..."), the popup or page it opens is titled "Add <thing>", and so is the button that saves it. Never "New", "Create" or "Record" (a pill may say "New item": that is a state). A change is saved with "Save" / "Save changes"; "Save and add another" stands beside it where many go in one after the other; an invoice, kept before it counts, has "Save" and "Save and verify" |
| Where Add is | `PageHeader actions`, for the tab that is open, with Import / Count stock before it, always there. An empty list shows it once more in its middle (`emptyCta`, `EmptyState cta`), at the same size. A second list on a page has its own Add at its `Section` title |
| Titles | one `h1`, the sidebar's name. A page with tabs keeps that one title on every tab, and a tab's list has no title of its own that says the tab again. The (i) is the kit's `tip` (`PageHeader`, `TabsBar`, `Section`, `Field`), never an `<InfoTip>` put into a title by hand; where only some tabs have one, the others pass `tip=""`, so the strip stays the same one and the cursor on it |
| Width | `<PageShell>` with no `maxWidth` |
| Day by day, month by month | `<PeriodStepper>`: the same two arrows on the Daily book, the Fuel book and the Retail P&L |
| A list's tools | one row (§7 "Filter bar"): "Search" over the box, its hint says what it looks through ("UPC or name"), with no "Search ..." and no dots; each filter has its label and starts with "All" |
| Tab counts | `<TabsButton count>`, `todo` when they wait for the person; never "(3)" typed into the name |
| Empty lists | a title with no full stop, one sentence of what to do, the button. A list that never had anything shows no search or filters over it |
| A picker of a list | `<PickOrAdd>`; nothing picked reads "— Select —" |
| What is needed | the star alone (`required`); a box without one may stay empty, and says no "(optional)" |
| Column names | UPC, Item, Department, Category, Price group, Vendor, Quantity, Units in a case, Invoice number, Total (of an invoice). One word for one thing on every page; no "Qty", "#" or "no." (the register's own "POS no" is Gilbarco's) |
| What an item costs and sells for | **Unit cost**, **Case cost**, **Case discount**, **Total cost** (of a line), **Retail price**, **Margin %**, **Profit** (owner, 2026-12-29: "cost, price, retail price jo bhi sahi naming convention ha"). Never "Price", "Cost" or "Margin" alone, "Cost of one", "Sells at" or "You charge". Margin is the percent of the retail price; percent of the cost is a markup, and is shown nowhere |
| Price and margin boxes | side by side, each fills the other (`<MarginInput>`); without a cost the margin box waits and says for what. A price ending in 9 is offered, never put in by itself |

## 8. Access — no access, no control

If a person cannot open a page, they must not see the tab, link,
button or row action that leads there. Not an empty tab, not a
button that bounces to the dashboard, not a dropdown that 403s on
change. The control disappears.

This is enforced by the kit, not by per-page checks:

- **Route access lives in ONE table**: `frontend/src/lib/access.ts`
  (`ROUTE_ACCESS`). Every authed route in `App.tsx` is wrapped in
  `<Gate>`, which reads it. `access.test.ts` walks `App.tsx` and
  fails when a route has no entry — a new page cannot ship
  unmapped.
- **Links hide themselves.** `ButtonLink`, `TabsLink` and `AppLink`
  render nothing when `canAccess(to)` is false (an in-app `href` is
  checked the same way). Use `AppLink` instead of React Router's
  `Link` inside the shell; `fallback="text"` keeps the words for a
  link inside a sentence.
- **Every store capability is its own permission box** (owner,
  2026-12-02): Departments, Chart of accounts, Custom fields, Fuel
  setup, Register connection, TV display, Roles & access, Payroll & shifts, Billing
  and Support tickets each have their own row in the grid. A page
  or button for one of them asks that box (`perm=` / its
  `lib/access.ts` row), never the area it used to ride on and never
  `identity.role` (Auth INVARIANTS "Every store capability is its
  own box").
- **Every Retail list: Add, Edit, Delete; never Active / Inactive**
  (owner, 2026-12-25; Departments since 2026-12-10). Delete has a box
  of its own that starts unticked for every store, its Admin included;
  the platform turns it on from the store page's Admin role. No Status
  column, no "Show inactive", no "Inactive" mark, no Archive and no
  switch beside a Delete (2026-12-30): a deleted item, vendor, expense
  name or field of the Daily book leaves every list and picker, the days
  and invoices it was on keep their numbers, and adding the same code,
  name or number brings it back. Something the register still fills is
  not deleted: the sentence says who is on it. Only what the app itself
  gives (a built-in Daily book field) has an On / Off switch. The Departments page shows Add (and Import)
  for `departments.create`, a row's Change for `departments.update`
  and Delete (asked first, `confirmTone="danger"`) for
  `departments.delete`. A store's Admin holds Delete only once the
  platform turns it on from the store page's Admin role. A deleted
  department leaves every list and picker; the days it sold on keep
  their numbers; adding the same name brings it back. A register
  number no department holds is the bell's `departments.missing`,
  and the Departments page lists each one above the table ("Sold on
  the register, not set up": number, the register's name, what it sold
  on its latest day) with **Set up**, which opens Add with the number
  and that name filled in; the store only picks the type.
- **A department is one of five types** (owner, 2026-12-23, retail
  only): Merchandise, Lottery, Service, Fuel, Misc (Other Income), in one
  "Department type" select box, never a wall of cards
  (`DepartmentAnswerFields`, `useDepartmentAnswer`); a line under it
  says what the picked type holds.
  Each opens only its own box: Taxable / Non taxable for Merchandise,
  "Your commission (%)" for Lottery and Service, none for the other
  two. The name picks the type and the percent beforehand; a pick that
  does not look like the name says "This name looks like ..." with a
  button that takes it, and never refuses the save. A changed percent
  asks "Starts on". Under it sits every field of the register's own
  department screen ("Same as on your register"), visible, and **no
  field that screen does not have** (owner, 2026-12-23: "sirf gilbarco
  wali field rakho"), but one he asked for: Taxable opens **"Sales tax
  (%)"**, which may stay empty. "Negative department" is there for every
  type. The type sits beside POS dept no, on one row.
- **A form of more than a few boxes gets room** (owner, 2026-12-23:
  "spacing itni out ha"): `ds-form--roomy` on the `ds-form` (larger
  labels and boxes, one gap between rows, a hint nearer its own box than
  the next label), short boxes two to a row, never one stretched over
  the whole popup. Look at it on a desktop and at 375px before it ships.
- **In or Out belongs to the Chart of accounts, never to the
  department's form.** A department nobody has placed is first in that
  list as "Waiting for you", with In, Out and Don't show side by side
  (`SegmentedControl`). A placed one has the same three in a `Select`
  and nothing else (owner, 2026-12-24); the line it is on is named under
  its figure, never offered as a list.
  The Departments page shows the place and one banner with a link.
- **An expense is typed on the Daily book's Expenses tab, never on the
  P&L** (owner, 2026-12-30). The page has two tabs, Daily and Expenses,
  each with its own address, on one month (`StoreBookMonthStepper`); a
  person with one of the two boxes sees that one. "+ Add expense" is the
  page's button; "+ Add other income" stands at its own list's title.
- **The Daily book takes amounts, nothing else** (owner, 2026-12-29). A
  field of the store's own is added and changed on the Chart of
  accounts' Custom fields tab: "+ Add field" over a card for In and one
  for Out, "Edit fields" on each: Edit and Delete on the store's own, a
  switch on the built-in ones. The popup asks where the field goes
  first (`SegmentedControl` with `boxes`, each side with a few words), and chooses
  nothing for the person. A tab nobody there may use is not drawn.
- **The five department types are fixed** (owner, 2026-12-23): no page
  adds, renames or deletes them, and the accounting rules behind them
  never show. A name shows in the person's language (`groupName`).
  There is no ready-made list of departments to pick from (owner,
  2026-12-16): an empty list offers "+ Add department" and "Import
  from Modisoft", the same two buttons as the page header.
- **The store's Admin role is the platform's to edit** (owner,
  2026-12-10). The superadmin store page's Roles tab lists Admin
  first, with what it opens and an Edit popup (the shared
  `PermissionMatrixTable`, only the boxes of the store's open
  modules). A store page never shows an editor for its own Admin.
- **A role grid offers only the store Admin's boxes** (owner,
  2026-12-06). Every editor of a store's roles or a person's access
  (Roles & access, a role's page, the user form, the superadmin's
  store page) passes `available` to `PermissionMatrixTable` from
  `adminBoxes(...)` and lists only `areasWithBoxes(...)`
  (`lib/permissions.ts`); a new role is saved through
  `onlyAllowed(...)`. A box a role already had stays as it was. The
  server refuses more (Auth INVARIANTS "Only the store Admin's
  boxes"). There is no platform-wide Default permissions page.
- **Sidebar and section hubs** derive visibility from the same table
  (`filterNavForRole`). Nav items carry `roles` and `flag` only —
  never a duplicated `perm`.
- **Every role's sidebar has one structure** (owner, 2026-12-03:
  "People, Permissions, Stores … appear in different locations
  depending on the section or role"). The groups come in one order,
  with the same names, for every role; each person sees only the
  items their role and access open, and a group with nothing left
  disappears:

  | Group | Store (admin, employee) | Platform (superadmin, staff) |
  |---|---|---|
  | **Dashboard** | a direct link | a direct link |
  | The work | **MSB**, **Retail** (Daily book, Transactions, Fuel, Purchases, Price book, Retail P&L, Store reports: this order, no headings among them; owner, 2026-12-31) | **Customers**: Users (store logins), Stores |
  | **People** | Employees, Roles & access, Time clock, Payroll, Schedule, Punch credentials | — |
  | **Money** | Bank accounts, Reconcile, Bank rules | Billing |
  | **Reports** | Monthly P&L (with Money services), Data export, Audit log; each business's own reports are in MSB and Retail | — |
  | **Setup** | Store settings (General, Money services, Billing, Referrals), Departments, Categories (with Money services), Chart of accounts, TV display (with Money services, or where the store bought it) | — |
  | **Account** / **System** | Account: Notifications, My activity, Devices | System: Team (tabs Team, Team roles), Tickets, Audit log, Announcements, Maintenance, Devices |

  There is no owner column: no owner role, no Owner overview (owner,
  2026-12-04, "a to z"). Whoever owns a store is its Admin.

  The rules behind it:
  - **People** is where whoever signs in, and what each may do,
    lives for a store: logins and every roles or permissions page.
    Never a role grid under Setup or the work. The platform has no
    People group (owner, 2026-12-09): the stores' logins are
    Customers → Users, above Stores, and the platform's own team and
    its roles are System → Team (`TeamTabs`).
  - **Setup** is how the store is set up; **Account** is the
    person's own pages only. A store setting never goes in Account.
  - **System** is a platform login's last group, in Account's place
    (owner, 2026-12-07): the platform's own pages (Tickets, Audit
    log, Announcements, Maintenance) plus the person's Devices. A new
    platform-wide page that is not a store, a person or money goes
    here.
  - The person's own **Settings** (Profile, Security) open from the
    top-right user menu ("Settings", `UserMenu.tsx`) and nowhere in
    the sidebar (owner, 2026-12-04): one way in, for every role.
  - A new page joins the group its job belongs to, in the one order
    above. A group that exists for one side only (store or platform)
    names its roles; a store page inside it is offered to every store
    login (`STORE_LOGIN_ROLES`) and its `perm` in `lib/access.ts`
    decides, never a role's name (owner, 2026-12-08: "jis ki
    permission duga woo dikhega").
  - The URLs did not move with the groups (Departments is still
    `/account/departments`); the trail follows the sidebar.

  A page with parts of its own shows them as **route tabs** under its
  header (`components/SuperadminTabs.tsx`, `components/TeamTabs.tsx`), never as
  another sidebar item:
  - Billing: Overview / Discounts;
  - Team: Team / Team roles.

  Every tab has its own URL; its page keeps the parent's title and
  trail. One store's details and actions live on its page (Stores →
  a store). A new platform page joins a group above. It never repeats
  another page's figures: the old Controls page did, and now
  redirects to the Dashboard.
- **Platform pages gate on staff permissions, never on the role**
  (owner, 2026-11-30). The superadmin's pages also open to platform
  staff, each by its `sa_<area>.<action>` permission
  (`api/Modules/Staff`). The page's row in `access.ts` carries the
  read permission, and each control carries its own `perm`
  (`perm="sa_stores.update"`). Never `role === "superadmin"`: that
  hides the control from staff who hold it. The superadmin holds
  every permission, so nothing changes for them.
  - A staff role's grid is the shared `PermissionMatrixTable`, with
    `available` leaving out the boxes the editor does not hold: a
    staff user sees and gives only their own.
- **One page per job, the same for every role** (owner, 2026-12-03:
  no duplicate pages). The platform's ticket queue is the same
  `<DataTable>` as a store's Support page: a row opens its
  conversation underneath (`expandedRow` + `TicketThread`), Claim /
  Release sit in the row's menu. A store's billing is ONE page,
  Settings → Billing (`AdminSubscription`); the old
  `/admin/subscription` address forwards there because emails link
  to it. A second page for the same job is removed and its address
  forwarded, never kept beside the first.
- **A group only for a superadmin inside a store** (owner, 2026-11-20):
  **Developer** carries `impersonation: true` in `NAV` and shows only
  while a superadmin is signed in AS the store (`session-status.
  impersonation`). The store's own people never see it; its pages send
  them home and the server refuses them (`api/Modules/Developer`). Such a
  group is read only, so it works on a read-only impersonation.
- **A store's work is grouped by business** (owner, 2026-11-19): **MSB**
  (money services: MSB daily book, transfers, customers, returned
  checks, the check cashing link, MSB reports, check cashing report;
  ACH batches are a tab of Money → Reconcile, on this menu only for
  someone without the bank) and **Retail** (convenience store / gas station: daily
  book, transactions, fuel, purchases, price book, Retail P&L,
  store reports).
  Each business carries its own report center; the **Reports** group
  holds the store's own (Monthly P&L, Data export, Audit log), for
  whoever holds a page's box, the Admin too (owner, 2026-12-30: "jis k
  pass role k ander permission hongi usko dikhenga"). A group shows
  only what the store's module switches turn on, so a pure
  money-services store never sees Retail and a gas station's MSB holds
  only its check work. A renamed group keeps its old `/hub/<slug>`
  link working (`RENAMED_SECTIONS` in `routes/SectionHub.tsx`).
- **A module still being built** sits behind an opt-in store switch
  (`OPT_IN_NAV_FLAG_KEYS`, e.g. check cashing's `check_desk`): no
  store sees it until a superadmin turns it on, and no other page
  links to it until it is finished. The Fuel book is past that: on in
  every Retail store, its switch only turns it off (no pumps).
- **A separate app inside DineroBook** (check cashing: a product a
  store buys on its own, like the competitors sell it) is a *view*,
  not a sidebar group. A "Back office | Check cashing" switch in the
  top bar (at the top of the drawer on a phone) swaps the whole
  sidebar for the app's own (`CHECK_NAV`) and opens on the app's main
  job (check cashing: Cash a check), never on a hub of tiles: the
  first sidebar entry is that page.
  The back office's MSB group carries ONE link into the app ("Check
  cashing", owner 2026-11-19), which opens it like the switch. The
  app's own pages never join `NAV`; that link is not back office work
  (`hasBackOffice`) and the command palette lists it once, with the
  app's pages.
  The URL decides the view; personal pages (profile, sessions,
  support) keep the last one. The switch shows only where the store
  has the app AND the person has back office rights too; someone with
  only the app's rights always lands in it and never sees the switch.
  Each person's last view is remembered on the device and the first
  page after sign-in opens there.
- **Check cashing is a desk program** (owner, 2026-11-09: "the full
  screen must be used at all times and no page scrolling … so it
  feels like a software"). Every check cashing page is a `DeskPage`
  (`components/DeskPage.tsx`), never `PageShell`: it fills the window
  and the window never scrolls (`.app-shell--desk .app-content` is
  `overflow: hidden`). Fixed parts (trail, header, the action bar)
  stay put; only boxes scroll inside themselves — `DeskPane` for one
  box that takes the room left, `DeskColumns` for side-by-side boxes,
  `DeskForm` for a form whose fields scroll above a fixed
  `FormActions` bar (it keeps the help bubble's corner free).
  The fixed parts never give height to the boxes: the frame keeps
  every direct child at `flex-shrink: 0` (a squeezed header painted
  its subtitle over the first box), and only `DeskPane` /
  `DeskColumns` / `DeskForm` or a page's own filling block shrink.
  Desktop only: under 1024 px wide
  (`useDeskScreen`) the frame shows "works on a desktop computer"
  instead of the page. It also works only on the store's one
  activated computer (CheckCashing INVARIANTS "One computer"); on any
  other browser the frame shows a lock screen: in the Check Desk
  Windows app an Admin can activate this computer or move check
  cashing here (confirm popup; once in 30 days) and a cashier is told
  to ask an Admin, and a plain browser gets the app to download. The
  Windows app itself is check cashing only: no app switch, no back
  office page, search or bell item. A page about the computer itself
  (Settings → Devices) opens before it is activated
  (`<DeskPage anyComputer>`). `DeskPage.test.tsx` fails
  when a check cashing route skips the frame or the CSS loses the
  no-scroll rules.
- **The Check Desk Windows app has a face of its own** (owner,
  2026-12-26: beside the back office installed as a web app, one logo
  for both confuses people). Its mark is the family turned around, a
  green paper check on a black square
  (`static/check-desk-logo.svg`; the back office keeps the `$` on
  green), on the program's icon, its sign-in and over its sidebar. Its
  signed-out pages are drawn by `DeskAuthChrome`, which `AuthChrome`
  picks inside the app (`inDesktopApp()`): the form beside a check going
  through the scanner, nothing of the website and no "create account".
  A page never asks which app it is in to draw a second version of
  itself: only the shell, the auth chrome and the sign-in do.
- **A window that cannot open** (an ended plan, a store or a login
  without check cashing) is one `GateScreen`
  (`components/GateScreen.tsx`): a mark, one line, why and who can
  change it, the buttons. Never an empty shell with a sidebar.
- **Something plugged into the computer** is shown on one page, check
  cashing's Settings → Devices, never in a page's own box: connected
  with its model, or what is wrong and what to do about it, one
  sentence for each cause. It looks again by itself, so plugging it in
  is enough, and a page that needs it links there ("Check the scanner
  and camera"). The live camera is `useCamera` + `CameraView`
  everywhere.
- **Check cashing pictures** (check front/back, ID front/back, the
  customer's photo) go through ONE component pair in
  `components/CheckPictures.tsx`: `PictureSlot` (the saved picture
  plus Camera and File buttons, shown only to someone who may change
  it) and `PictureView` (a thumbnail that opens large in a popup).
  The webcam is the store PC's (`Permissions-Policy: camera=(self)`);
  the server re-encodes every picture, so the page sends what it has.
  A file becomes base64 through `fileToBase64` (`lib/files.ts`), and
  a picture or download is fetched through `fetchBlob` (`lib/api.ts`,
  same sign-in refresh as `api()`), never a page's own copy.
- **A taxpayer number (SSN / ITIN)** shows masked (`•••-••-1234`)
  through ONE component, `TinValue` (`components/CtrDetails.tsx`):
  a manager's Show button asks the server (a POST, audited every
  time) and the number stays on screen only until the page closes.
  It is typed in a password box with autocomplete off, an empty box
  keeps the number on file, and it never goes into a table column, a
  CSV or a toast. A customer's CTR details are edited in ONE popup,
  `CtrDetailsDialog`, from the profile and from Cash a check alike.
- **The scanner is the default on Cash a check** (owner, 2026-11-11:
  cashiers know "open the program, hit Enter"). `CheckScanBar`
  (`components/CheckScanBar.tsx`) is the one way numbers get in: in
  the Check Desk Windows app it opens with "Scan check" focused and
  Enter scans; without a scanner the MICR line box has the focus and
  Enter fills the boxes (`lib/micr.ts` `parseMicrLine`, the one MICR
  parser). After a save or clear the focus returns there. Scanner
  messages go through `lib/scanner.ts` only.
- **Cash a check says what is next** (owner, 2026-12-30: easy to use).
  The check with its front picture big enough to read, then company and
  customer, and on the right the review and the cash to pay, always in
  view. One line names the one missing thing (`data-step`) and Enter
  goes there: a scan lands on the amount, Enter on the company or the
  customer (the company's regulars are offered first), then on the
  first warning to tick or on Cash check. In the search, Enter takes
  the only match or adds the name nobody has; with several it waits for
  a pick. The pay popup opens on its yes (`ConfirmDialog`
  `confirmFirst`, for a keyboard flow like this one, never a delete).
- **Check cashing reports read from the back office.** The desk is the
  separate app on one computer; what Admins read about it
  elsewhere is the back office "Check cashing report"
  (`routes/CashedChecksReport.tsx`, a normal `PageShell` page in the
  MSB group, phone friendly, view only). A period's totals are ONE
  component, `CheckTotalsGrid` (`components/CheckTotals.tsx`), on that
  report and on the desk's Checks page.
- **A check is one popup everywhere** (`CheckDetailModal`,
  `components/CheckDetail.tsx`; owner, 2026-12-30). A row in any list
  of checks carries a single "Open" (or opens on click); the popup
  shows the pictures large, the facts, and every action this person
  may take: Edit, Mark bad, Void, Delete. No action buttons on the
  rows. Delete asks through `ConfirmDelete` and says it is for good.
- **A bad check is one popup everywhere** (`components/BadCheck.tsx`).
  A manager marks a cashed check bad from the check's popup
  (`ReportBadCheckDialog`, "Mark bad"); the row then carries a "Bad
  check · $X left" pill and the popup "View bad check", which opens
  `BadCheckModal` — the same popup the Bad checks page opens from a
  row: what is owed, the payments, "Record payment" and the
  manager's "Write off" (a danger confirm that asks why). Status
  tones keep their one meaning: open = warning (money still owed),
  paid back = success, written off = negative.
- **In-page actions that are not links** declare what they need:
  `<Button perm="purchases.update">` and `RowActions` items with
  `perm: "users.update"` drop themselves. The value mirrors the
  `require_permission(...)` on the API route the click calls.
- **Roles are not permissions.** `identity.role === "admin"` as a
  show/hide condition is a change request: a custom access role
  (R-3) can grant or withhold any right, and a role check ignores
  it. Ask `hasPermission(resource, action)` or `canAccess(path)`.
- **A view-only role has a page list, not just permissions.** The
  Accountant (fixed access: Reports, each P&L, tax pack) may only
  open the pages in `ACCOUNTANT_PAGES` (`lib/access.ts`) — the SPA
  twin of the server's route list in
  `api/Core/Permissions/accountant.py`. `canAccessWith` checks it
  before the table, so an `open` page (dashboard, notifications,
  support) is closed to them unless listed, and a refused page sends
  them home with `homePathFor` (`lib/home.ts`, the one answer for
  signing in, moving to another store and "Go to my home page": Reports
  for an accountant, the dashboard for whoever holds its box, else the
  first page of the person's own sidebar). A page that shows several downloads
  hides each one the viewer's sign-in would be refused (Data export).
- **One Dashboard for everybody** (owner, 2026-12-30). One page, one
  title, one order of cards; each card shows with its own box and its
  module, never by the role's name or by which other box the person
  has. Which card asks what: `api/Modules/Dashboard/SCENARIOS.md`. A
  card that is not theirs is not there: never a 0, "All clear" or
  "Pending" in its place. With no card at all the page says "Nothing
  to show yet".
- **The Dashboard is minimal, and each person's own** (owner,
  2027-01-01). Everybody starts with a few big cards; anything else is a
  card a person adds in **Customize**, for themselves, from our list. A
  new figure joins that list (`cardsOf`), it does not join everybody's
  page. What waits for a person is a line of the one To do card, never a
  tile of its own. No resizing. A card is a `<DashCard>`: a quiet title,
  one big figure, a line under it.
- **Money figures a role must not see never leave the server.**
  Hiding a tile in the SPA is not the gate: the dashboard builds a
  block only for the people allowed to see it and sends null (or no
  key) to everyone else, and the SPA renders the block only when it
  arrives. The profit cards (`ProfitCard`,
  owner 2026-11-27) are one per business, Monthly P&L and Retail P&L,
  each for whoever holds that P&L's box (`_pl_cards` in the Dashboard
  controller); a store with both shows both (owner, 2026-12-30).
- **One store switch.** Whoever may move between stores (an
  accountant whose sign-in is linked to several stores, or a store
  admin or employee who works at several stores) does it
  through the top-bar store chip and the shared Switch Store popup
  (`SwitchStoreModal`). The chip appears only when there is somewhere
  to go; it only lists and switches (no "+ Add store", no overview),
  and a switch lands on that person's home page
  (`homePathFor`).
- **Tests sign someone in.** `src/test/setup.ts` seeds a
  full-permission admin before every test, so an isolated component
  renders its controls. A test about a narrower person overwrites
  `db.identity` in its own `beforeEach`.

## 9. Enforcement

- PR review checklist: any `<select>` with 2 boolean-shaped options,
  any `window.confirm`, any `toFixed(2)` on money, any `.slice(0,10)`
  on a date is a change request. **So is a component that duplicates
  something in section 6's table.**
- When you fix a drift, fix ALL instances of that drift in the same
  PR — one pattern, everywhere, or the standard erodes again.
- **An app-wide consistency change is not done until it is written
  down.** Any PR that makes something the same across the software
  (one control, one bar, one message, one behaviour) adds or updates
  the rule in this file — and, when it is a rule every change must
  respect, a line in `CLAUDE.md` "Design system" — in the SAME PR,
  with the shared component to use and what it replaces. Where a
  grep can catch a relapse, add it to `lib/sourceGuards.test.ts`.
  Owner's standing rule (2026-10-21).

## 10. Language — English and Spanish

Set 2026-11-04 (Spanish in the app). Each person picks **English** or
**Español** under Settings → Profile; it is saved on their account
(`User.language`) and follows them to every device. Signed-out pages
carry an **EN | ES** switch (`LanguageSwitch` in `AuthChrome`),
remembered on that device. After sign-in a saved profile choice wins;
a person who never chose (NULL, answered as null) keeps what the
device shows, so pressing ES at sign-in carries on into the app.
**English is the default and never changes** for anyone who does not
pick Spanish; the browser's own language is not used.

- **Words come from the translator, never typed in a covered screen.**
  `const t = useT();` then `t("login.title")`. The English words live in
  `frontend/src/i18n/en.ts`, the Spanish in `frontend/src/i18n/es.ts`.
  `es.ts` is typed against `en.ts`, so a key missing in Spanish, or a
  typo in a key, fails `npm run build`. Keys are `<area>.<what>`;
  shared words (`common.cancel`, `common.loading`) are reused, not
  re-added per screen.
- **Placeholders, never glued pieces:** `t("pager.showing", { first,
  last, total })` with `{first}` in both languages. Word order differs
  between the two; `i18n.test.tsx` fails when the placeholders differ.
- **The sidebar** keeps `NAV` in English (it names URLs, page titles
  and the breadcrumb trail) and shows each title and label through
  `navWord()` (`frontend/src/i18n/navWords.ts`). A new NAV label needs
  its Spanish there; `navWords.test.tsx` fails otherwise.
- **Server messages** stay English on the wire. The few sentences a
  covered screen can receive are listed in
  `frontend/src/i18n/serverMessages.ts` and come back in Spanish
  through `apiErrorMessage`; anything unlisted shows the server's
  English as before. `tests/Modules/Auth/test_spa_server_messages.py`
  fails if the API stops sending a listed sentence.
- **Dates** use the person's language for month and weekday words
  through the shared formatters (§4); the store-timezone rule is
  unchanged. **Money keeps US punctuation** ($1,234.56) in both
  languages, so amounts match receipts and bank statements. Never pass
  a locale to `Intl` in a screen.
- **Names stay as typed:** store, company (Intermex, Maxi, Barri),
  customer and employee names, and anything a person entered, are never
  translated. Each language's own name ("English", "Español") is shown
  untranslated so a person can always find theirs.
- **Covered screens are listed** in `COVERED_FILES`
  (`frontend/src/i18n/coverage.test.ts`). That guard fails when a
  covered file gains English typed directly in JSX text, in a `label`,
  `placeholder`, `title` or `aria-label`, or in an error setter.
  Moving a screen into Spanish = translate it, add a Spanish render
  test using `englishLeftovers()` (`frontend/src/test/i18n.ts`), and
  add the file to the list. A covered file never goes back.
- **Tests stay in English.** `src/test/setup.ts` resets the language to
  English after every test; existing tests find English text, which is
  the proof English did not change. A Spanish test sets
  `setLanguage("es")` itself.
- **Counts use `tn()`**, never `count === 1 ? "entry" : "entries"`:
  `tn("daily.entries", n, fmtNumber)` picks the `.one` / `.other` key
  by the language's plural rules ("1 entrada", "3 entradas").
- **Config tables hold keys, not words.** A table of boxes, tabs or
  columns (`SERVICE_KINDS`, `DAILY_TAB_DEFS`, the money-owed
  `DIRECTION` table) types its `label` as `MessageKey` and the screen
  renders `t(label)`. The coverage guard accepts a `label:` only when
  it is a real key.
- **Kit components translate their own words** (MonthCalendar's
  weekdays and legend, PeriodStepper's "Previous day", the confirm
  buttons), so every page that uses them is covered at once. Month
  headings use `formatMonthYear()`, weekday headings
  `weekdayNamesShort()` (`lib/datetime.ts`), never an English
  array of names. A full weekday name is
  `weekdayNameLong(dayIndex)` (Monday = 0) and a month on its own
  `monthName(month, "long" | "short")`.
- **Markup inside a sentence uses `tNodes()`**:
  `tNodes("customer.selectedOne", { winner: <strong>{name}</strong> })`
  keeps the sentence whole in each language and styles only the
  piece, instead of gluing "Selected: " + `<strong>` + " (winner)".
  A sentence whose wording changes with a case (one credit or two,
  a verb that agrees) gets one key per case, never joined fragments.
- **Stored values stay English; the screen shows a label.** A value
  the API stores and filters on (a transfer's service "Money
  Transfer", its status "Sent") is never translated in the data: the
  form and filters still send the English value, and the screen shows
  it through `serviceLabel()` / `statusLabel()`
  (`lib/transferKinds.ts`), as `<option value="Sent">Enviado</option>`.
  An unknown stored value is shown as stored. A new stored value needs
  its label key there. The same holds for a batch status
  (`batchStatusLabel()`, `api/batches.ts`), a returned check's status
  and payment method (`returnCheckStatusLabel()`,
  `paymentMethodLabel()`, `api/returnChecks.ts`), a shift status
  (`timeClockStatusLabel()`, `api/timeclock.ts`) and a built-in role
  (`roleLabel()`, `api/roles.ts`); a status pill takes its tone from
  the stored value and its words from the label. Permission areas and
  actions go through `resourceLabel()`, `actionLabel()` and
  `actionShort()` (`components/PermissionMatrixTable.tsx`); the
  one-letter chips have their own keys because first letters collide
  in Spanish (Editar / Eliminar). A label helper is called during
  render, never at module level, so it follows a language switch.
- **Form schemas hold keys.** zod keeps the message it was built with,
  so a schema's message is a translator key
  (`z.string().min(1, "transfer.nameRequired")`) and the field shows
  `tIfKey(errors.x?.message)`, which translates a key and passes any
  other text through.
- **Table columns are built during render** (`transferColumns(t)` in
  the component body, not a module-level constant), so their headings
  follow a language switch. The coverage guard also checks a column's
  `header: "…"` and template attributes such as
  ``title={`Transfer #${id}`}``.

**Glossary** (use these words everywhere, so the same English word is
always the same Spanish word):

| English | Spanish |
|---|---|
| Admin (store role) | Administrador — never "Superadministrador" |
| Employee | Empleado |
| Daily book | Libro diario |
| Money transfer / Transfers | Envío de dinero / Envíos |
| Money order | Giro postal |
| Over / short | Sobrante / Faltante |
| Cash drop | Depósito de efectivo |
| Lock day | Cerrar el día |
| Federal tax | Impuesto federal |
| Fee | Comisión |
| Store | Tienda |
| Settings | Configuración |
| Sign in / Sign out | Iniciar sesión / Cerrar sesión |
| Save changes / Cancel | Guardar cambios / Cancelar |
| Unsaved changes | Cambios sin guardar |
| Lock / Unlock (button) | Cerrar / Reabrir |
| In / Out (daily book columns) | Entradas / Salidas |
| Cash In / Cash Out (boxes) | Entrada de efectivo / Salida de efectivo |
| Forward balance | Saldo inicial |
| Safe balance | Saldo de la caja fuerte |
| Cash deposit (to the bank) | Depósito bancario en efectivo |
| Check deposits / On hold | Depósitos de cheques / Retenidos |
| Owed to us / We owe | Nos deben / Debemos |
| Expected back / We pay this back | Se espera de vuelta / Lo devolvemos |
| Payroll / Purchases / Expenses | Nómina / Compras / Gastos |
| Cash purchases (Daily book line) | Compras en efectivo |
| For store use (on an invoice) | Para uso de la tienda |
| Sales / Sales tax / Taxable | Ventas / Impuesto de venta / Gravable |
| Payouts | Pagos a beneficiarios |
| Payout (one transfer) | Pago a beneficiario |
| Sender / Recipient | Remitente / Beneficiario |
| Confirmation # | # de confirmación |
| Processed by | Atendido por |
| Batch (ACH) | Lote |
| Receipt (transfer) | Recibo |
| Receipt (register / POS) | Recibo |
| Transaction / Transaction number (register), never "ticket" | Transacción / Número de transacción |
| Dashboard | Panel |
| Returned check | Cheque devuelto |
| Batch (returned checks the bank sent back together) | Lote |
| Cleared / Held (ACH batch) | Acreditado / Retenido |
| Time clock | Reloj checador |
| Login (a person's sign-in) | Acceso |
| Role / Custom access | Rol / Acceso personalizado |
| Accountant | Contador |
| Shift / Clock in / Clock out | Turno / Marcar entrada / Marcar salida |
| Schedule / Paystub | Horario / Talón de pago |
| Passkey | Llave de acceso |
| Referrals / Referral code | Referidos / Código de referido |
| Audit log | Registro de auditoría |
| Bank transaction | Movimiento bancario |
| Matched (bank row to daily book) / Dismiss | Conciliado / Descartar |
| Needs you / Done / Waiting for the bank (Reconcile tabs) | Requiere su atención / Listos / Esperando al banco |
| Bank rule / Template | Regla bancaria / Plantilla |
| Monthly P&L / P&L categories | P&L mensual / Categorías del P&L |
| Retail P&L / Expense categories | P&L de la tienda / Categorías de gastos |
| Expense / Other income / Other cash | Gasto / Otros ingresos / Otro efectivo |
| Report / Report center | Reporte / Reportes |
| Commit (an import) | Confirmar |
| Linked stores | Tiendas vinculadas |
| Add-on / Free trial | Complemento / Prueba gratis |
| Ticket (support) / Reopen | Ticket / Reabrir |
| Pair / Unpair (TV) | Vincular / Desvincular |
| Register (POS) / Tenders / Void | Caja / Formas de pago / Anular |
| Price book / Vendor / UPC | Lista de precios / Proveedor / UPC |
| Unit cost / Case cost / Case discount / Total cost | Costo unitario / Costo por caja / Descuento por caja / Costo total |
| Retail price / Margin % / Total retail | Precio de venta / Margen % / Venta total |
| Superadmin | Superusuario |
| Claim / Release (ticket) | Tomar / Soltar |
| Two-factor (2FA) / Recovery code | Verificación en dos pasos / Código de recuperación |
| Maintenance mode | Modo de mantenimiento |

Spanish uses the formal "usted" ("Inicie sesión", "Revise su correo").
Sentence case applies in both languages (§7b).

Covered so far: the home page and `/features`; sign-in (sign-in, store picker, 2FA code step,
forgot / reset password), the app shell (sidebar,
top bar, user menu, theme button), and the kit's loading text, pager,
confirm buttons and unsaved-changes bar and prompt; the MSB daily
book (month calendar, day editor, every box and popup, money owed,
checks on hold, and its server messages), with the kit month calendar
and day / week / month stepper; transfers (the list, new and edit
forms, detail page and delete popup, receipt, sender search and
recent recipients, and their server messages), with the kit's table
error, retry button, toasts, info tip and row actions; the store's
Dashboard, customers and merge, ACH batches, returned checks
and their payments, and the shell pieces every page can show (store
gate, impersonation bar, command palette, help panel, announcement
banner, install button, 404, and the rest of the kit); the team pages
(employees and their form, logins, roles and access, role edit, the
permission grids, payroll, schedule, punch credentials, the time
clock and the paystub); the Subscribe plan picker and the billing
server messages it can show; settings (profile, passkeys, store info
and hours, password, money services, billing and
referrals tabs), the account pages (notifications, devices, my
activity), the audit log and its shared table and filters, data
export and the switch store popup; the bank pages (accounts,
transactions, matching to the daily book, rules, the rule form and
its sentence); the monthly P&L, its edit form and P&L categories, the
report center, every report page and the Intermex report import;
signup, the payment-received page, billing and subscription with its
cancel popup, support tickets and their conversation, and the TV
display console and country editor; the store daily book (month
calendar and day sheet),
register transactions, one transaction, and item movement. The day sheet's
layout comes from the server in English: a column, section or field
we ship words for (`sb.col.<column>`, `sb.<key>`) shows through
`storeBookLabel()` (`api/storebook.ts`), and one the server adds or
renames shows as sent. A transaction's kind shows through `ticketKindLabel()`
(`api/posimport.ts`); one it does not know shows as sent. The rest of
the back office too: purchase invoices and their form, the
price book (items, vendors and their popups) and departments. The first platform pages: permissions, platform
reports, the platform audit log, discounts, maintenance, rule
templates, controls, the email log, setup progress, health, stores and
tickets, and the 2FA screens (code step, recovery code, enrolment). A
store plan or billing cycle shows through `planLabel()` /
`billingCycleLabel()` (`api/billing.ts`) and a ticket's status or
category through `ticketStatusLabel()` / `ticketCategoryLabel()`
(`api/support.ts`); a value they do not know shows as sent. Server
figures and setting names on the health page (`DATABASE_URL`, Stripe's
mode, a price key) stay as sent. Then billing, feature flags, the
platform dashboard, announcements, the store form, the platform report
list and the BI report page. A BI report's title is its report
center name (`reportName.<key>`); its column and total names are the
server's field names and stay as sent, like the dashboard's company
names. A banner level, an activity kind or detail the SPA does not
list shows as sent. The new store's default admin name is written in
the reader's language, since once saved it is the person's own name.
Then platform users and the store page. A trial status
(`exempt`, `active`, `expiring_soon`, `grace`, `expired`) and a recent
transfer's status show in the reader's language; one the SPA does not
list shows as sent. A module or flag name on the store page is the
server's label and stays as sent.
Emails follow the same rule: a person who picked Español gets their
emails in Spanish, everyone else (never chose, English) gets English
exactly as before. The words live in
`api/Modules/Notifications/Services/email_text.py` (`EN` / `ES`); a
template reads them through `t()` / `th()` and types no English, and
`tests/Modules/Notifications/test_email_text.py` fails otherwise.
Translated: the shared footer, password reset, the new sign-in alert,
the trial reminder, the daily summary, the locked-day digest, ticket
updates (to the store and to the platform), announcements and the
missed-shift digest, with their pushes. An announcement's message is
the superadmin's own words and goes out as typed; only its frame is
translated. A ticket reply is the person's own words too. The TV board's own words (its title,
the sample subtitle) are board content and stay as the store types
them; the country picker names each country in the reader's language
(`Intl.DisplayNames`) but saves the English name, as before. Add-on
names, taglines and prices come from the server and show as sent. An audit row's
action and target show through `auditActionLabel()` /
`auditTargetLabel()` (`components/auditFilters.ts`); a slug they
don't know, and the server-written summary, show as sent. Bank
category names come from the server (the store can rename its P&L
lines), so they show as stored. A P&L line shows through
`monthlyLineName()` (`api/monthly.ts`): the store's own name as typed,
the name we ship in the person's language. The report registry is
server text too: a report we ship words for (`reportName.<key>`,
`reportDesc.<key>`, `reportCat.<key>`) shows translated, one added on
the server first shows as sent, and so do the values inside report
rows (period P&L lines, customer buckets, statuses). The help articles
(`lib/help/registry.ts`) are still English.

## 11. The bell — one place for "something to do"

The top-bar bell (`components/NotificationBell.tsx`) is the only place
the app tells a signed-in person that work is waiting: a day not
locked, cash due back, bank rows to check, an old returned check. It
is on for every store (owner, 2026-11-04; permanent, no switch, since
2026-12-16).

- **Fixed size, fixed spot.** The button is 2.25rem square between the
  install button and the theme toggle. Its count is a `CountBadge`
  drawn on top of it, capped at "9+", hidden at 0. The bar never moves
  whether the count is 0 or 12.
- **The label carries the count:** "Notifications, 3 need attention" /
  "Notifications, none". The badge is `aria-hidden`.
- **The panel** is a Radix Popover (§5): Escape and outside click
  close it, focus returns to the bell, it scrolls inside (max 70% of
  the screen) and is the full width of a phone less 0.5rem a side.
  Each row is an `AppLink` to the page that fixes it (icon, one-line
  title, one detail line) plus a Dismiss button labelled "Dismiss for
  today: <title>". Overdue rows use the warning tone, today's the info
  tone. Empty: "You're all caught up." Footer: "Dismissed items come
  back tomorrow if they are still open."
- **Dismiss lasts one store day**, per person. The row leaves at once,
  a toast says "Dismissed for today." with Undo. During a superadmin
  "Sign in as" the bell shows but Dismiss does not (`can_dismiss`).
- **No access, no control:** a row whose page `canAccess` refuses is not
  shown, and the server only sends items the person's permissions,
  modules and features allow.
- **Items about the person** (`personal: true` in `BELL_ITEMS`: a
  store's invite) have no Dismiss button and show in whichever store
  the person is signed in to; they go once the person answers them on
  the page they link to.
- **Adding an item** is a server source (rules in
  `api/Modules/Notifications/CLAUDE.md`) plus one row in `BELL_ITEMS`
  (`lib/bellItems.ts`): words, icon, link — sentence case, every word
  through `t()` with `bell.*` keys in English AND Spanish (§10; the
  bell is a covered screen), counts as one/many key pairs, money
  through `fmtMoney2`, days through `dayWords` (Today / Yesterday
  against the STORE's day). The row is
  typed `Record<BellKind, …>`, so a server kind without its row fails
  `npm run build`. Never a new top-bar banner or badge for the same
  job.
- Tests: `NotificationBell.test.tsx` (size at 0 / 3 / 12, labels,
  links, access, dismiss, Undo, refused dismiss, Sign in as) and
  `lib/bellItems.test.ts` (every row's words and link).

## 12. What's new — one list of what changed

The list of what changed in the app (owner, 2027-01-02), opened from the
person's menu (the avatar in the top bar). It is news, never work: what
needs doing is the bell's (§11), and a message from the platform is an
announcement.

- **It never opens by itself** and is never a banner. A small neon dot
  sits on the avatar (drawn on top, the bar never moves), and the menu
  row says "New", until the person opens the list. The avatar's label
  says it in words.
- **The entries are code**, `WHATS_NEW` in `lib/whatsNew.ts`, newest
  first, so a feature and its news go live together. Every PR that
  changes something a store notices adds one: a title, one or two
  sentences in the words of the screen, English AND Spanish (§10), its
  day and its page. Fixes nobody saw and platform-only work get none.
  Keep the newest 20.
- **No access, no news** (§8): an entry names its module, its page or a
  permission box, and only people who may use it read it. The Check Desk
  app shows check cashing's only. A platform login with no store reads
  them all, without links.
- **Read is per person**, on their login (`whats_new_seen`, the number of
  the newest entry), so it follows them to another computer; it only
  goes up. Nothing from before the login was made is new. "Sign in as"
  shows no dot and marks nothing.
- Tests: `lib/whatsNew.test.ts`, `components/UserMenu.test.tsx`,
  `tests/Modules/Auth/test_whats_new_seen.py`.

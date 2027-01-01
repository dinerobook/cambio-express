// Server error messages the translator knows (UI-STANDARDS §10).
//
// The API answers in English. Rather than change the shape of any
// live response, the SPA recognises the exact English sentences that
// covered screens can receive and shows the current language's words
// for them. Anything not listed shows the server's English as before.
//
// tests/Modules/Auth/test_spa_server_messages.py fails if a sentence
// listed here no longer appears in the API source, so a server-side
// rewording can't silently fall back to English.

import { getLanguage, t, type MessageKey } from "./index";
import { formatDate, formatTimestamp, isIsoDay } from "../lib/datetime";

export const SERVER_MESSAGES: Record<string, MessageKey> = {
  "Invalid username or password": "login.invalidCredentials",
  // Maintenance mode refuses store writes (api/Core/Maintenance.py)
  "DineroBook is being updated. Saving is paused for a few minutes — your data is safe. Please try again shortly.": "saMaint.writeBlocked",
  "This store has been disabled. Contact support.": "login.storeDisabled",
  "This computer could not be checked. Try again.": "checkCashing.notChecked",
  // Signing in to the Check Desk Windows app (Auth/Services/desk_login.py)
  "Check cashing is not available for this store. Contact DineroBook to add it.": "desk.notOnForStore",
  "Your login cannot use check cashing. Ask your store's Admin to give you access.": "desk.noAccessForLogin",
  "Check Desk is for stores. Sign in with a store login.": "desk.storeLoginOnly",
  "Invalid verification code": "login.invalidVerificationCode",
  "Invalid recovery code": "login.invalidRecoveryCode",
  "Invalid or expired pending session": "login.sessionExpired",
  // A new login's fields (Auth/Services/new_login.py)
  "Enter the person's full name.": "loginFields.nameNeeded",
  "An email address is required. It is how this person signs in.": "loginFields.emailNeeded",
  "Enter a valid email address.": "loginFields.emailBad",
  "Another login already uses this email.": "loginFields.emailTaken",
  "Enter a valid phone number.": "loginFields.phoneBad",
  "The name is too long.": "loginFields.nameLong",
  "Address line 1 is too long.": "address.line1Long",
  "Address line 2 is too long.": "address.line2Long",
  "The city name is too long.": "address.cityLong",
  "Pick a US state.": "address.stateBad",
  "Enter a 5-digit ZIP code, or ZIP+4 (12345-6789).": "address.zipBad",
  // Price book (Catalog)
  "An item cannot be linked to itself.": "srv.itemSelfLink",
  "An item cannot hold itself.": "srv.packSelf",
  "Another item holds this one, so it cannot be a carton.": "srv.packHeld",
  "Type how many it holds: 2 or more.": "srv.packUnits",
  "Item name is required.": "srv.itemNameNeeded",
  "Set your store's timezone first (Setup, Store settings).": "count.timezoneFirst",
  "Type a name.": "srv.nameNeeded",
  "A UPC this short is each store's own, so no product can have it.": "srv.productShort",
  "This is not a UPC.": "srv.productBadCode",
  // Departments (DayClose)
  "That list changed. Refresh the page.": "srv.listChanged",
  "The commission can't start after today.": "dept.commission.sinceInvalid",
  "Changing departments you have needs Departments Edit.": "dept.needsEdit",
  // The Daily book's Expenses tab and its names, and the Retail P&L
  // (RetailPL/Services: entries, expense_categories, figures)
  "Pick what the money was for.": "exp.whatNeeded",
  "Pick where the money came from.": "exp.whatIncomeNeeded",
  "Pick how it was paid.": "exp.howNeeded",
  "Type an amount above zero.": "exp.amountNeeded",
  "This one was changed meanwhile. Open it again to see it as it is now.": "exp.server.changed",
  "That one was not found. Refresh the page.": "exp.server.gone",
  "This month's fuel cost fills itself from Fuel → Invoices. To use your own figure, press “Change the fuel cost” on the Retail P&L.": "exp.server.useFuelInvoices",
  "This month's fuel cost was changed by hand. To use another figure, press “Change the fuel cost” on the Retail P&L.": "exp.server.fuelChanged",
  "A Daily book line has the lottery commission. To use your own figure, press Change on that line of the Retail P&L.": "exp.server.useLotteryLine",
  "That category was not found. Refresh the page.": "expCat.server.gone",
  "The starting list changed. Refresh the page and pick again.": "expCat.server.startChanged",
  "Pick at most one year.": "rpl.rangeTooLong",
  "That line is not on this month's statement.": "rpl.fig.gone",
  "That amount is too large.": "rpl.fig.tooLarge",
  // Daily book
  "Amount must be greater than zero.": "daily.amountPositive",
  "Daily report is locked — unlock it before editing.": "daily.serverLocked",
  "No daily report logged for this date": "daily.serverNoReport",
  "Line item not found": "daily.serverEntryNotFound",
  "Lock failed": "daily.lockFailed",
  "Unlock failed": "daily.lockFailed",
  "Enter a valid time (HH:MM).": "daily.serverBadTime",
  "That's more than is still outstanding on this entry.": "daily.serverMoreThanOutstanding",
  "A return can't be dated before the entry it settles.": "daily.serverReturnBeforeEntry",
  "The settle-by date can't be before the entry's own day.": "daily.serverSettleByBeforeDay",
  "That entry isn't open for a return any more.": "daily.serverNotOpen",
  "Returns are recorded against this entry. Remove them first, then remove this entry.": "daily.serverHasReturns",
  "Returns already recorded against this entry add up to more than that amount.": "daily.serverReturnsExceed",
  "This payback is linked to a return check. Edit it from Books → Return Checks (update the payment).": "daily.serverPaybackEdit",
  "This payback is linked to a return check. Remove it from Books → Return Checks (delete the payment).": "daily.serverPaybackRemove",
  "A settle-by date needs the entry marked as coming back.": "daily.serverSettleByNeedsMark",
  "A return can't itself be marked as coming back.": "daily.serverReturnMarked",
  // Transfers
  "Transfer not found": "transfer.serverNotFound",
  "This store has business-hours enforcement on. Transfers can only be logged during the configured open hours — update them on /app/settings if this should be allowed.": "transfer.serverOutOfHours",
  "A payout is paid to the recipient in cash, so it can't be paid by debit card.": "transfer.serverPayoutCard",
  "A payout has no fee: the recipient is paid the full amount.": "transfer.serverPayoutFee",
  "An employee from the store roster must be selected as Processed by before saving.": "transfer.serverEmployeeRequired",
  // Subscribe (checkout and billing portal)
  "Invalid plan selected.": "subscribe.serverInvalidPlan",
  "No billing account on file. Subscribe to a plan first.": "subscribe.serverNoBillingAccount",
  "Billing isn't configured on this server yet. An administrator needs to set STRIPE_SECRET_KEY in the deployment environment before this button works.": "subscribe.serverNotConfigured",
  "Stripe's billing portal isn't configured yet. An admin needs to enable + save the Customer Portal in the Stripe Dashboard before this button works.": "subscribe.serverPortalNotConfigured",
  "Payment service error. Please try again.": "subscribe.serverPaymentError",
  // ACH batches
  "Batch not found": "batch.serverNotFound",
  "This pull already has a batch.": "batch.pullHasBatch",
  // Closing a month (Monthly/Services/closing.py)
  "This month does not tally yet. Open the Tally tab to see why.": "close.doesNotTally",
  "This month is already closed.": "close.already",
  "This month can't be closed yet.": "close.notYet",
  "There is nothing in this month to close.": "close.empty",
  "This month is closed. Reopen it to change it.": "close.noEdit",
  // The owners' shares (Monthly/Services/profit_split.py)
  "Give every owner a name.": "split.nameNeeded",
  "An owner's name is too long.": "split.nameLong",
  "Use at most two decimals in a percentage.": "split.decimals",
  "Every owner needs a share above 0%.": "split.aboveZero",
  "That is too many owners.": "split.tooMany",
  "Two owners have the same name.": "split.sameName",
  "The shares must add up to 100%.": "split.mustAdd",
  // Return checks
  "Return check not found": "returnCheck.serverNotFound",
  "Payment not found": "returnCheck.serverPaymentNotFound",
  "Payment amount must be > 0.": "returnCheck.serverAmountPositive",
  "Returned batch not found": "returnCheck.serverBatchNotFound",
  "This batch still has checks. Move them to another batch before deleting it.": "returnCheck.serverBatchHasChecks",
  "Return check is already fully recovered.": "returnCheck.fullyRecovered",
  "Remove this check's paybacks before deleting it.": "returnCheck.serverDeleteHasPaybacks",
  // Platform → Billing (Superadmin controller)
  "Stripe refused to change this code. Nothing was changed.": "saDisc.serverStripeRefused",
  "Billing isn't set up on this server, so the code can't be changed in Stripe. Nothing was changed.": "saDisc.serverNotConfigured",
  "Only a cancelled store whose data is being kept can get a deletion date.": "saBill.serverRestartRefused",
  // Team (api/Modules/Staff) and tickets
  "This person's role has permissions you do not have, so you cannot change or delete their login. Ask someone who has those permissions.": "staff.serverAboveYou",
  "Someone you would delete made a role with permissions you do not have. Ask someone who has those permissions.": "staff.serverHandOver",
  "People outside your team have this role, so you cannot change it. Ask the person above you.": "staffRoles.serverNotYours",
  "This ticket is closed. Reopen it first.": "saTix.serverClosed",
  // Fuel book (api/Modules/Fuel)
  "An amount cannot be below zero.": "fuel.server.badGallons",
  "That invoice is already paid. Undo its payment on the Payments tab first.": "fuel.server.paid",
  "A fee cannot be more than the card money it comes off.": "fuel.server.feeMore",
  "There is no card money on that day for that payment number.": "fuel.server.noCardMoney",
  "That payment number is not card money the jobber holds.": "fuel.server.notHeld",
  "That card row is already paid. Undo its payment first.": "fuel.server.rowPaid",
  "That fee is already paid. Undo its payment first.": "fuel.server.feePaid",
  "What this payment settles has changed since you opened it. Look at the new amount, then save again.": "fuel.server.changed",
  "An invoice in the payment is not open.": "fuel.server.invoiceNotOpen",
  "A card row in the payment is not open.": "fuel.server.cardNotOpen",
  "A fee in the payment is not open.": "fuel.server.feeNotOpen",
  "Give the fee's amount.": "fuel.server.feeAmount",
  "Give the grade a name.": "fuel.server.gradeName",
  "The shares of a blend add up to 100%.": "fuel.server.blendSum",
  "That fuel grade was not found.": "fuel.server.gradeGone",
  "The fuel grades changed. Open the page again.": "fuel.server.gradesChanged",
  // The rest of Retail (Daily book, Departments, Price book, Purchases)
  "This day is locked. Unlock it before making changes.": "srv.dayLocked",
  "This day is before the register Daily book was switched on, so it stays as it was.": "srv.beforeRegister",
  "UPC is required.": "srv.codeNeeded",
  "Vendor name is required.": "srv.vendorNeeded",
  "Invoice number is required.": "srv.invoiceNoNeeded",
  "Finish 1 new item first.": "srv.finishNewItem",
  "Pay one vendor at a time.": "srv.payOneVendor",
  "This invoice was changed meanwhile. Open it again to see it as it is now.": "srv.invoiceChanged",
  "An invoice was changed meanwhile. Look at the total again.": "srv.payTotalChanged",
  "Vendor not found.": "srv.vendorGone",
  "Item not found.": "srv.itemGone",
  "Invoice not found.": "srv.invoiceGone",
  // The bank row that paid it (Catalog/Services/bank_rows.py)
  "The bank cancelled this transaction.": "srv.bankCancelled",
  "This transaction was dismissed as already handled. Restore it first.": "srv.bankDismissed",
  "This transaction has another answer already. Undo that first.": "srv.bankAnswered",
  "Pick the invoices of one vendor.": "srv.oneVendor",
  "Purchases is not switched on for this store.": "srv.purchasesOff",
  "Department not found": "srv.deptGone",
  "Transaction not found": "srv.txGone",
  "An invoice needs at least one grade.": "srv.invoiceNeedsGrade",
  "Tick at least one invoice, card row or fee.": "fuel.pay.tickSomething",
  "Each share is more than 0% and at most 100%.": "srv.shareRange",
  "A blend cannot be mixed from itself.": "srv.blendSelf",
  "A fee cannot be below zero.": "srv.feeBelow",
  "This field is always on.": "srv.lineAlwaysOn",
  "A field your store added has no switch. Delete it instead.": "srv.lineNoSwitch",
  "That field was not found. Refresh the page.": "srv.lineGone",
  "Could not read the uploaded file.": "srv.badFile",
  "No header row with Department Name and Depart Type was found. Export the departments from Modisoft and upload that file.": "srv.noDeptHeader",
  "No header row with Scan Code and Item Description was found. Export the price book from Modisoft and upload that file.": "srv.noItemHeader",
  "That bank category was not found.": "srv.bankCategoryGone",
  "Payment type not found.": "srv.payTypeGone",
  // Employees (Admin/Services/employees.py): every person once
  "This person signs in with this email at their own store. Only they can change it.": "employee.emailTheirs",
  "This person already has a login. Unlink it first.": "srv.personHasLogin",
  "This person signs in at their own store. Use Remove from this store.": "srv.personOfOtherStore",
  // Schedule (TimeClock/Services/shifts.py)
  "End time must be after start time. Split overnight shifts into two rows (one per calendar day).": "srv.shiftTimes",
  "That roster member isn't on this store's team.": "srv.notOnTeam",
};

/** Sentences with a name, a number or a date in them: `{name}` stands
 *  for what the server put there. A quote stands for either kind. A
 *  date shows as the pages show it, in English too. */
export const SERVER_PATTERNS: Record<string, MessageKey> = {
  "“{name}” is always in the list. Use that one.": "expCat.server.builtIn",
  "“{name}” is already in Expenses.": "expCat.server.inExpenses",
  "“{name}” is already in Other Income.": "expCat.server.inIncome",
  "A bank rule puts transactions on “{name}”. Change that rule first (Money → Bank & rules).": "expCat.server.inRule",
  "Keep the name to {max} characters.": "expCat.server.tooLong",
  "A department named '{name}' already exists.": "srv.deptTaken",
  "POS dept no {code} already belongs to '{name}'.": "srv.posTaken",
  "You have '{name}' already.": "srv.defaultThere",
  "There is already a field named '{name}'.": "srv.lineTaken",
  "A field named '{name}' is on already. Switch that one off first: Chart of accounts, Custom fields.": "srv.lineOnAlready",
  "Your store has added a field named '{name}'. Delete it first: Chart of accounts, Custom fields.": "srv.lineOwnThere",
  "A deleted field is named '{name}'. To have it back, add it again with Add field.": "srv.lineDeletedName",
  "Departments on '{name}': {names}. Put them somewhere else first: Chart of accounts, Departments.": "srv.lineDepartments",
  "The register still fills '{name}' from a department deleted long ago: {names}. Set up its number first: Departments.": "srv.lineOldDepartments",
  "Payment types on '{name}': {names}. Put them somewhere else first: Chart of accounts, Payment types.": "srv.linePayments",
  "The register fills '{name}' from: {names}. Its day close is not on for this store's Daily book. Ask DineroBook support to switch it on first.": "srv.lineRegisterOff",
  "'{user}' uses '{name}' in its formula; change that first.": "srv.lineUsedBy",
  "Give payment type {code} a name: its line on the Daily book is called that.": "pay.needName",
  "The register has sent payment type {code}, so it stays in the list. Change its kind instead.": "srv.payTypeSent",
  "The Daily book has a line '{name}' already. Choose that kind of payment, or give payment type {code} another name.": "srv.payTypeBuiltIn",
  "Number {code} is in the list already. Close this and change it there.": "pay.add.taken",
  "A vendor named '{name}' already exists.": "srv.vendorTaken",
  "'{name}' is itself a carton. Pick the single item.": "srv.packIsPack",
  "An item with UPC '{code}' already exists.": "srv.itemTaken",
  "A deleted item has the UPC '{code}'. Add it again to bring it back.": "pb.server.itemDeleted",
  "There is already a category called '{name}'.": "srv.categoryTaken",
  "There is already a price group called '{name}'.": "srv.priceGroupTaken",
  "Type the price of this group.": "itemList.priceNeeded",
  "This UPC is already '{name}'.": "srv.productTaken",
  "A deleted vendor is named '{name}'. Add it again to bring it back.": "pb.server.vendorDeleted",
  "Invoice '{number}' already exists for this vendor.": "srv.invoiceTaken",
  "Invoice '{number}' is already paid.": "srv.invoicePaid",
  "Invoice '{number}' was paid in cash. Change how it was paid first.": "srv.invoiceInCash",
  "Invoice '{number}' has its bank transaction already.": "srv.invoiceInBank",
  "The invoices come to {total} and the bank transaction to {amount}.": "srv.invoicesDiffer",
  "This date cannot be right. Check the year.": "invForm.dateWrong",
  "Finish {n} new items first.": "srv.finishNewItems",
  "'{name}' was deleted from the price book. Press Remove on its line and scan it again: it is a new item now.": "srv.itemGoneOnPaper",
  "Type how many are in a case of '{name}'.": "srv.caseSizeNeeded",
  "Invoice {number} is already saved, dated {date}.": "srv.fuelInvoiceTaken",
  "Grade number {code} is already set up.": "srv.gradeTaken",
  "There is already a grade named '{name}'.": "srv.gradeNameTaken",
  "{name} is in another grade's mix: it keeps its tank.": "srv.gradeInMix",
  "{name} has stick readings or deliveries: it keeps its tank.": "srv.gradeHasStick",
  "{name} holds figures or is in a blend, so it stays.": "srv.gradeStays",
  "The file has more than {max} items.": "srv.tooManyItems",
  "The file has more than {max} departments.": "srv.tooManyDepts",
  "{name} already uses this email at this store.": "srv.emailOfPerson",
  "Somebody at your store already uses this email.": "srv.emailOfColleague",
  "{name} has payroll, hours or transfers of their own, so the two can't be joined.": "srv.personHasOwn",
  "Payroll is off for {name}. Switch it on in Edit employee, on the Payroll tab.": "srv.payrollOff",
  "No shift {id} on this store's schedule.": "srv.shiftGone",
  "{name} is already clocked in.": "srv.alreadyIn",
  "{name} is already clocked in, since {date}. Fill in Clock out for this shift, or finish the other one first.":
    "srv.secondOpenShift",
  "{name} is not currently clocked in.": "srv.notIn",
  "{name} is not currently clocked in — start a shift before taking a break.": "srv.breakNotIn",
  "{name} is already on break.": "srv.alreadyOnBreak",
  "{name} is not currently on break.": "srv.notOnBreak",
};

const PATTERNS = Object.entries(SERVER_PATTERNS).map(([template, key]) => ({
  key,
  names: [...template.matchAll(/\{(\w+)\}/g)].map((m) => m[1]),
  match: new RegExp(`^${template
    .replace(/[.*+?^$()|[\]\\]/g, "\\$&")
    .replace(/'/g, "['\"]")
    .replace(/\{\w+\}/g, "(.+?)")}$`),
}));

/** A stored moment (UTC), shown on the store's clock as in a list. */
const ISO_MOMENT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/;

function withValues(text: string): string | null {
  for (const p of PATTERNS) {
    const found = p.match.exec(text);
    if (found) {
      return t(p.key, Object.fromEntries(p.names.map((name, i) => {
        const value = found[i + 1];
        return [name, isIsoDay(value) ? formatDate(value)
          : ISO_MOMENT.test(value) ? formatTimestamp(value) : value];
      })));
    }
  }
  return null;
}

/** The server's `message` in the current language when known. A 429
 *  (rate limit) carries a library sentence, so it is matched by
 *  status instead. English returns `message` as sent, but for the
 *  dates in it. */
export function translateServerMessage(message: string, status?: number): string {
  if (getLanguage() === "en") return withValues(message.trim()) ?? message;
  if (status === 429) return t("common.tooManyAttempts");
  const text = message.trim();
  return Object.hasOwn(SERVER_MESSAGES, text) ? t(SERVER_MESSAGES[text])
    : withValues(text) ?? message;
}

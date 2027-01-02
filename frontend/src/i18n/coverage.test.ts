import { describe, expect, it } from "vitest";

import { en } from "./en";

// Translation guard (UI-STANDARDS §10). Every file listed here has
// been moved onto the translator: its visible words come from
// `t(...)` (i18n/en.ts + es.ts), never typed in English directly.
// A covered file that gains a raw English string fails here.
//
// Moving another screen into Spanish = translate it, then add its
// file to COVERED_FILES. Files leave this list only by being deleted.
export const COVERED_FILES = [
  // Sign-in
  "routes/Login.tsx",
  "routes/ForgotPassword.tsx",
  "routes/ResetPassword.tsx",
  "routes/JoinStore.tsx",
  "routes/MyInvites.tsx",
  "components/InviteModal.tsx",
  "components/StoreInvites.tsx",
  "components/StoreRolePicker.tsx",
  "components/AuthChrome.tsx",
  "components/LanguageSwitch.tsx",
  // The product pages: home page and /features
  "routes/Home.tsx",
  "routes/Landing.tsx",
  "components/LoginShowcase.tsx",
  "components/StoreScene.tsx",
  "components/HomeSections.tsx",
  "components/SiteFooter.tsx",
  "components/DayExample.tsx",
  "components/SiteNav.tsx",
  "components/SiteSections.tsx",
  "lib/productFeatures.ts",
  "lib/siteNav.ts",
  "lib/exampleDays.ts",
  // App shell
  "components/AppShell.tsx",
  "components/SlimSidebar.tsx",
  "components/UserMenu.tsx",
  "components/WhatsNewModal.tsx",
  "components/ThemeToggle.tsx",
  "components/NotificationBell.tsx",
  "components/UnsavedChangesHost.tsx",
  "components/PageCrumbs.tsx",
  "components/SwitchStoreModal.tsx",
  // Kit pieces every screen shows
  "components/ui/Breadcrumbs.tsx",
  "components/ui/FormActions.tsx",
  "components/ui/Loading.tsx",
  "components/ui/Pager.tsx",
  "components/ui/DataTable.tsx",
  "components/ui/FilterBar.tsx",
  "components/ui/MonthCalendar.tsx",
  "components/ui/PeriodStepper.tsx",
  // Daily book
  "routes/DailyBook.tsx",
  "routes/EditDailyBook.tsx",
  "routes/DailyBookSettlements.tsx",
  "routes/DailyBookTile.tsx",
  // Transfers
  "routes/Transfers.tsx",
  "routes/NewTransfer.tsx",
  "routes/EditTransfer.tsx",
  "components/TransferForm.tsx",
  "routes/TransferDetail.tsx",
  "routes/TransferReceipt.tsx",
  "components/TransferKindPill.tsx",
  "components/DebitCardCheckbox.tsx",
  "components/FederalTaxPreview.tsx",
  "components/StoreListField.tsx",
  "components/SenderAutocomplete.tsx",
  "components/RecipientSuggestions.tsx",
  "lib/transferKinds.ts",
  "lib/dayList.ts",
  // Kit pieces the transfer screens show
  "components/ui/TableStates.tsx",
  "components/ui/ErrorState.tsx",
  "components/ui/Toast.tsx",
  "components/ui/InfoTip.tsx",
  "components/ui/RowActions.tsx",
  // Subscribe (plan picker)
  "routes/Subscribe.tsx",
  // Step 4a: dashboard, customers, ACH batches, return checks
  "routes/Dashboard.tsx",
  "routes/Customers.tsx",
  "routes/Batches.tsx",
  "components/AchAutoReconcile.tsx",
  "components/AchDayPill.tsx",
  "routes/BatchForm.tsx",
  "routes/ReturnChecks.tsx",
  "routes/ReturnCheckForm.tsx",
  "routes/ReturnCheckBatches.tsx",
  "routes/ReturnCheckBatch.tsx",
  "routes/ReturnCheckBatchForm.tsx",
  "routes/ReturnCheckParties.tsx",
  "components/ReturnChecksHeader.tsx",
  // Team: employees, logins, roles and the time clock
  "routes/Employees.tsx",
  "routes/EmployeeForm.tsx",
  "routes/AdminUserForm.tsx",
  "routes/RolesAccess.tsx",
  "routes/RoleEdit.tsx",
  "routes/AdminTimeClock.tsx",
  "routes/AdminTimeClockSchedule.tsx",
  "routes/AdminTimeClockCredentials.tsx",
  "routes/TimeClock.tsx",
  "routes/TimeClockPaystub.tsx",
  // Settings and account pages
  "routes/Settings.tsx",
  "routes/SettingsMoneyServices.tsx",
  "routes/AccountNotifications.tsx",
  "routes/AccountSessions.tsx",
  "components/RegisterComputers.tsx",
  "components/ManagerCode.tsx",
  "components/AdvancedSettingsCode.tsx",
  "routes/AccountActivity.tsx",
  "routes/Departments.tsx",
  "routes/AdminAuditLog.tsx",
  "components/AuditTable.tsx",
  "components/AuditActionBadge.tsx",
  "components/auditFilters.ts",
  "routes/AdminReferrals.tsx",
  "routes/AdminDataExport.tsx",
  // Check cashing
  "routes/CashCheck.tsx",
  "components/CheckActivity.tsx",
  "components/CheckDetail.tsx",
  "components/CheckPartyPicker.tsx",
  "components/CheckPictures.tsx",
  "components/CheckScanBar.tsx",
  "components/CheckAppOnly.tsx",
  "components/CheckSettingsTabs.tsx",
  "components/CameraView.tsx",
  "components/DeskAuthChrome.tsx",
  "components/GetCheckDesk.tsx",
  "routes/CheckCashingDevices.tsx",
  "components/BadCheck.tsx",
  "routes/BadChecks.tsx",
  "routes/CheckCompliance.tsx",
  "components/CtrDetails.tsx",
  "routes/CheckChecks.tsx",
  "routes/CashedChecksReport.tsx",
  "components/CheckTotals.tsx",
  "components/DeskPage.tsx",
  "components/WorkspaceSwitch.tsx",
  "routes/CheckCustomers.tsx",
  "components/CheckPartyList.tsx",
  "routes/CheckCustomerForm.tsx",
  "routes/CheckCompanies.tsx",
  "routes/CheckCompanyForm.tsx",
  "routes/CheckCashingSettings.tsx",
  "components/CheckCashingFields.tsx",
  "api/checkCashing.ts",
  // Bank
  "routes/Bank.tsx",
  "routes/BankTransactions.tsx",
  "components/BankCategoryCell.tsx",
  "components/BankRuleFromRow.tsx",
  "components/MonthClose.tsx",
  "components/MonthTally.tsx",
  "components/PLTransactions.tsx",
  "components/ProfitSplit.tsx",
  "routes/BankMatching.tsx",
  "routes/BankRules.tsx",
  "components/BankRuleForm.tsx",
  "components/BankRuleSentence.tsx",
  "components/BankCategoryOptions.tsx",
  "lib/bankRules.ts",
  "lib/bankMatching.ts",
  "lib/reconcile.ts",
  "components/ReconcileParts.tsx",
  // Signup, subscription, support, TV display
  "routes/Signup.tsx",
  "routes/SubscribeSuccess.tsx",
  "routes/AdminSubscription.tsx",
  "routes/SupportTickets.tsx",
  "components/TicketThread.tsx",
  "routes/TVDisplayAdmin.tsx",
  "routes/TVDisplayCountry.tsx",
  // Store daily book and register transactions
  "routes/StoreBookMonth.tsx",
  "routes/StoreBookDay.tsx",
  "routes/StoreBookAccounts.tsx",
  "components/StoreBookLines.tsx",
  "components/StoreBookSetupSteps.tsx",
  "components/DepartmentAnswerFields.tsx",
  "components/AddPaymentType.tsx",
  "components/StoreBookPaymentTypes.tsx",
  "routes/SuperadminStaff.tsx",
  "routes/SuperadminStaffRoles.tsx",
  "routes/SuperadminStaffRoleEdit.tsx",
  "components/TeamTabs.tsx",
  "routes/FuelDay.tsx",
  "routes/FuelGrades.tsx",
  "routes/FuelInvoices.tsx",
  "routes/FuelPayments.tsx",
  "components/FuelTabs.tsx",
  "components/RegisterFigure.tsx",
  "api/storebook.ts",
  "routes/Transactions.tsx",
  "routes/TransactionDetail.tsx",
  "components/Receipt.tsx",
  "components/ReceiptPanel.tsx",
  "components/CashierNamesModal.tsx",
  "components/TransactionsHeader.tsx",
  "routes/TransactionItems.tsx",
  // Developer tab (a superadmin signed in as the store)
  "routes/DeveloperFiles.tsx",
  "components/DeleteFilesDialog.tsx",
  "routes/DeveloperFile.tsx",
  "routes/DeveloperBoInBox.tsx",
  "routes/DeveloperBoInBoxFile.tsx",
  "components/DeveloperTabs.tsx",
  "api/developer.ts",
  "routes/ItemMovement.tsx",
  // Back office
  "routes/PurchaseInvoices.tsx",
  "routes/PurchaseInvoiceForm.tsx",
  "components/DepartmentsManager.tsx",
  "components/DepartmentModal.tsx",
  "components/DepartmentPicker.tsx",
  "components/DepartmentsToAnswer.tsx",
  "components/DepartmentImportModal.tsx",
  "routes/PriceBook.tsx",
  "components/PriceBookForms.tsx",
  "components/ItemLists.tsx",
  "components/AddItemModal.tsx",
  "components/ItemForm.tsx",
  "components/ItemFormCards.tsx",
  "routes/ItemPage.tsx",
  "routes/CountStock.tsx",
  "components/CountBoxes.tsx",
  "components/StockTab.tsx",
  "components/PriceChecksTab.tsx",
  "components/ItemStockCard.tsx",
  "components/ItemPurchases.tsx",
  "components/InvoiceLines.tsx",
  "components/InvoiceScan.tsx",
  "components/InvoiceScanned.tsx",
  "components/InvoiceRemove.tsx",
  "components/InvoiceNewItem.tsx",
  "components/InvoiceQuantity.tsx",
  "components/InvoiceView.tsx",
  "components/InvoiceBar.tsx",
  "components/PaymentFields.tsx",
  "components/PayVendor.tsx",
  "components/SuggestList.tsx",
  "lib/invoiceWords.ts",
  "routes/ItemListPage.tsx",
  "components/ItemPicker.tsx",
  "components/ScanBox.tsx",
  "components/FindItem.tsx",
  "components/PickOrAdd.tsx",
  "routes/SuperadminProducts.tsx",
  "routes/ModisoftImportModal.tsx",
  // Superadmin pages and the 2FA screens
  "routes/SuperadminAuditLog.tsx",
  "routes/SuperadminDiscounts.tsx",
  "routes/SuperadminMaintenance.tsx",
  "components/SuperadminTabs.tsx",
  "routes/SuperadminStores.tsx",
  "routes/SuperadminTickets.tsx",
  "routes/TwoFactor.tsx",
  "routes/SuperadminBilling.tsx",
  "routes/SuperadminDashboard.tsx",
  "routes/SuperadminAnnouncements.tsx",
  "components/StoreFormModal.tsx",
  "components/LoginFields.tsx",
  "routes/SuperadminUsers.tsx",
  "routes/SuperadminStoreDrill.tsx",
  "api/billing.ts",
  "api/support.ts",
  // Monthly P&L and reports
  "routes/Monthly.tsx",
  "routes/RetailPL.tsx",
  "routes/StoreBookExpenses.tsx",
  "components/StoreBookTabs.tsx",
  "components/StoreBookMonthStepper.tsx",
  "components/ExpenseForm.tsx",
  "components/ExpenseCategories.tsx",
  "components/RetailPLFigureForm.tsx",
  "components/StatementTable.tsx",
  "routes/EditMonthly.tsx",
  "routes/Categories.tsx",
  "routes/SuperadminCategoryTemplates.tsx",
  "routes/SuperadminStarterLines.tsx",
  "routes/SuperadminBanks.tsx",
  "api/monthly.ts",
  "routes/ImportReportModal.tsx",
  "routes/Reports.tsx",
  "components/ReportCenter.tsx",
  "components/ReportDrilldown.tsx",
  "routes/reports/AchVolume.tsx",
  "routes/reports/BankChargesByAccount.tsx",
  "routes/reports/BankRuleAudit.tsx",
  "routes/reports/BankTxnBreakdown.tsx",
  "routes/reports/ByDestinationCountry.tsx",
  "routes/reports/CancelledTransfers.tsx",
  "routes/reports/CashierProductivity.tsx",
  "routes/reports/CheckDeposits.tsx",
  "routes/reports/DailyDrops.tsx",
  "routes/reports/EmployeeActivity.tsx",
  "routes/reports/FeesVsTax.tsx",
  "routes/reports/HighValueTransfers.tsx",
  "routes/reports/NewVsReturning.tsx",
  "routes/reports/PeriodComparison.tsx",
  "routes/reports/ReturnedCheckStatus.tsx",
  "routes/reports/SalesByCompany.tsx",
  "routes/reports/SalesByEmployee.tsx",
  "routes/reports/SalesByService.tsx",
  "routes/reports/TopCustomers.tsx",
  "routes/reports/TopRecipients.tsx",
  "routes/reports/TopSenders.tsx",
  "components/PermissionMatrixTable.tsx",
  "components/RolePill.tsx",
  // The rest of the kit and the shell pieces every page can show
  "components/ui/Tabs.tsx",
  "components/ui/Modal.tsx",
  "components/ui/CopyField.tsx",
  "components/ui/PhoneField.tsx",
  "components/ui/Field.tsx",
  "components/ui/MoneyInput.tsx",
  "components/ui/DateInput.tsx",
  "components/ui/Empty.tsx",
  "components/ui/Alert.tsx",
  "components/ui/Button.tsx",
  "components/ui/Tooltip.tsx",
  "components/ui/Switch.tsx",
  "components/ui/KpiCard.tsx",
  "components/ui/IconButton.tsx",
  "components/ui/Checkbox.tsx",
  "components/ui/Pill.tsx",
  "components/ui/PageHeader.tsx",
  "components/ui/Section.tsx",
  "components/ui/Table.tsx",
  "components/ui/Select.tsx",
  "components/ui/Textarea.tsx",
  "components/ui/Input.tsx",
  "components/StoreGate.tsx",
  "components/GateScreen.tsx",
  "components/RouteErrorBoundary.tsx",
  "components/ui/PageSkeleton.tsx",
  "components/ui/PasswordInput.tsx",
  "components/SearchButton.tsx",
  "components/ErrorPages.tsx",
  "components/StatusPage.tsx",
  "components/CommandPalette.tsx",
  "components/HelpCenter.tsx",
  "components/AnnouncementBanner.tsx",
  "components/MaintenanceBanner.tsx",
  "components/ImpersonationBanner.tsx",
  "components/InstallAppButton.tsx",
  "components/RingChart.tsx",
  "components/MoneyChart.tsx",
  "components/dashboard/cards.tsx",
  "components/dashboard/Customize.tsx",
  "components/dashboard/DashCard.tsx",
  "components/dashboard/MoreCards.tsx",
  "components/dashboard/StandardCards.tsx",
  "components/dashboard/figures.ts",
  "components/ui/PanelButton.tsx",
  "components/RegisterActivity.tsx",
  "components/RequireAuth.tsx",
  "components/Gate.tsx",
  "components/Delta.tsx",
  "components/DayLinks.tsx",
  "components/DisplayTimezone.tsx",
  "components/BrandLink.tsx",
  "routes/NotFound.tsx",
  "routes/Home.tsx",
  "routes/SectionHub.tsx",
  // Shared pieces already on the translator, listed Dec 2026 so
  // English can't creep back in unnoticed.
  "components/AddressFields.tsx",
  "components/DayBookChrome.tsx",
  "components/EmployeeFields.tsx",
  "components/NobodyOnPayroll.tsx",
  "components/EmployeeFormModal.tsx",
  "components/LoginAccessForm.tsx",
  "components/NavTileGrid.tsx",
  "components/NavigateToAdd.tsx",
  "components/PartyNameInput.tsx",
  "components/ReportDayEntries.tsx",
  "components/ReturnCheckFields.tsx",
  "components/ReturnCheckFormModal.tsx",
  "components/ReturnCheckStatusPill.tsx",
  "components/dayEntriesDetails.tsx",
  "routes/PeriodPLRedirect.tsx",
];

const sources = import.meta.glob(
  ["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}", "!../**/*.d.ts"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;

function source(file: string): string {
  const key = Object.keys(sources).find((p) => p.endsWith(`/${file}`));
  if (!key) throw new Error(`covered file missing: ${file}`);
  return sources[key];
}

/** Source without comments, so prose in comments never trips it. */
function code(src: string): string {
  return src
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:"'`])\/\/.*$/gm, "$1");
}

// Text that is not a word to translate: symbols, numbers, the brand.
const NOT_WORDS = /^[\s$·|—–•…←→✓#%0-9.,:()+-]*$|^\$$|^(DineroBook|Check Desk)$/;
// Acronyms read the same in both languages: MRR, ACH, CSV.
const ACRONYM = /^[A-Z]{2,5}$/;
// Examples that read the same in every language.
const EXAMPLE = /^[\w.+-]+@[\w-]+\.[\w.]+$|^\+?[\d ()-]+$/;

function rawStrings(src: string): string[] {
  const body = code(src);
  const found: string[] = [];
  // JSX text between tags: >Sign in<
  // `(?<!=)`: an arrow's `=>` is code (`() => Promise<void>`), not a tag.
  for (const m of body.matchAll(/(?<!=)>([^<>{}]*[A-Za-z]{2}[^<>{}]*)</g)) {
    const text = m[1].trim();
    // Skip TypeScript, not JSX: generics and comparisons like
    // `useState<X | null>(null); … <` contain code punctuation.
    if (/[;=()&|]|=>/.test(text)) continue;
    // An object key between two JSX values: `a: <b>x</b>, name: <b>`.
    if (/^,?\s*\w+:$/.test(text)) continue;
    if (!NOT_WORDS.test(text)) found.push(text);
  }
  // Visible attributes: label="…", placeholder="…", title="…", …
  for (const m of body.matchAll(
    /\b(label|placeholder|title|aria-label|alt|confirmLabel|cancelLabel|message)="([^"]*[A-Za-z]{2}[^"]*)"/g,
  )) {
    // A prop that takes a translator key (`title="reportName.x"`) is fine.
    if (!EXAMPLE.test(m[2]) && !ACRONYM.test(m[2]) && !(m[2] in en)) {
      found.push(`${m[1]}="${m[2]}"`);
    }
  }
  // The same attributes as a template: title={`Transfer #${id}`}.
  for (const m of body.matchAll(
    /\b(label|placeholder|title|aria-label|alt|confirmLabel|cancelLabel|message|current)=\{`([^`]*)`\}/g,
  )) {
    const words = m[2].replace(/\$\{[^}]*\}/g, "");
    if (/[A-Za-z]{2}/.test(words)) found.push(`${m[1]}={\`${m[2]}\`}`);
  }
  // Object-literal labels and error setters: label: "…", setError("…")
  // (`header` is a DataTable column's heading).
  for (const m of body.matchAll(
    /\b(label|title|message|header):\s*"([^"]*[A-Za-z]{2}[^"]*)"/g,
  )) {
    // A config table naming its words by translator key is fine.
    if (!(m[2] in en)) found.push(`${m[1]}: "${m[2]}"`);
  }
  for (const m of body.matchAll(
    /\b(setError|setMsg|apiErrorMessage\([^,]+,)\s*\(?\s*"([^"]*[A-Za-z]{2}[^"]*)"/g,
  )) {
    // react-hook-form's form-wide error slot is named "root".
    if (m[2] !== "root") found.push(`${m[1]}("${m[2]}")`);
  }
  // A ternary between two English words: busy ? "Saving…" : "Save"
  // (capitalised, so CSS classes and option values don't count).
  for (const m of body.matchAll(/[?:]\s*"([A-Z][^"]*[a-z]{2}[^"]*)"/g)) {
    found.push(`branch "${m[1]}"`);
  }
  return found;
}

describe("translation guard", () => {
  it("finds every covered file", () => {
    for (const f of COVERED_FILES) expect(() => source(f)).not.toThrow();
  });

  it.each(COVERED_FILES)("%s shows no raw English", (file) => {
    expect(rawStrings(source(file))).toEqual([]);
  });

  it("catches the patterns it is meant to catch", () => {
    // Self-test: a guard that matches nothing guards nothing.
    const sample = [
      `<h2 className={x}>Sign in</h2>`,
      `<Field label="Email or phone">`,
      `navLink={{ to: "/x", label: "Create an account" }}`,
      `setError("Passwords do not match.");`,
      `{busy ? "Saving…" : "Save changes"}`,
      `{ key: "date", header: "Date" }`,
      `<PageHeader title={\`Transfer #\${id}\`} />`,
    ].join("\n");
    expect(rawStrings(sample)).toHaveLength(10);
    expect(rawStrings(`<Crumbs current={\`\${a} · \${b}\`} />`)).toEqual([]);
    expect(rawStrings(`<h2>{t("login.title")}</h2> // Sign in`)).toEqual([]);
  });
});

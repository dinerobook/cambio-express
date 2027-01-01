import { t, useT, type MessageKey } from "../i18n";
import { useSessionStatus } from "../api/account";
import { MONEY_SERVICES_MODULE } from "../lib/storeModules";

type Option = {
  value: string; label: MessageKey;
  /** Only a store with this business is offered it. */
  module?: string;
};

const TARGET_OPTIONS: readonly Option[] = [
  { value: "transfer", label: "audit.targetTransfer", module: MONEY_SERVICES_MODULE },
  { value: "daily_report", label: "audit.targetDailyReport", module: MONEY_SERVICES_MODULE },
  { value: "batch", label: "audit.targetBatch", module: MONEY_SERVICES_MODULE },
  { value: "expense", label: "audit.targetExpense", module: "module_day_close" },
  { value: "expense_category", label: "audit.targetExpenseCategory", module: "module_day_close" },
];

const ACTION_OPTIONS: readonly Option[] = [
  { value: "create", label: "audit.actCreate" },
  { value: "update", label: "audit.actUpdate" },
  { value: "delete", label: "audit.actDelete" },
  { value: "lock", label: "audit.actLock" },
  { value: "unlock", label: "audit.actUnlock" },
  { value: "status_changed", label: "audit.actStatusChanged" },
];

/** The Target and Action filters over an audit feed: the store's
 *  Audit log and a person's own Activity offer the same two, each
 *  business its own targets. What is picked (`target`) stays offered,
 *  or a link's filter would show as "All". */
export function useAuditFilters(target: string) {
  useT(); // follow the language
  const features = useSessionStatus().data?.features;
  const targets = TARGET_OPTIONS.filter((o) => (
    !o.module || !features || features.includes(o.module) || o.value === target
  ));
  const words = (options: readonly Option[]) =>
    options.map((o) => ({ value: o.value, label: t(o.label) }));
  return [
    { key: "target", label: t("audit.target"), any: t("audit.all"), options: words(targets) },
    { key: "action", label: t("audit.action"), any: t("audit.all"), options: words(ACTION_OPTIONS) },
  ] as const;
}

const ACTION_KEYS: Record<string, MessageKey> = {
  create: "audit.actCreate",
  created: "audit.actCreated",
  update: "audit.actUpdate",
  updated: "audit.actUpdated",
  delete: "audit.actDelete",
  deleted: "audit.actDeleted",
  lock: "audit.actLock",
  unlock: "audit.actUnlock",
  status_changed: "audit.actStatusChanged",
  expense_save: "audit.actExpenseSaved",
  expense_delete: "audit.actExpenseDeleted",
  expense_category_create: "audit.actExpenseCategoryAdded",
  expense_category_update: "audit.actExpenseCategoryChanged",
  expense_category_delete: "audit.actExpenseCategoryDeleted",
  // Typed on the Retail P&L itself, until 2026-12-30.
  retail_pl_entry_save: "audit.actRetailPlSaved",
  retail_pl_entry_delete: "audit.actRetailPlDeleted",
  retail_pl_figure: "audit.actRetailPlFigure",
  retail_pl_bank_line: "audit.actRetailPlBankLine",
  join_vendor_invoice: "audit.actInvoiceJoined",
  not_vendor_invoice: "audit.actInvoiceNotIt",
  bank_rule_goes_on: "audit.actRuleWentOn",
  bank_row_asks_again: "audit.actAsksAgain",
  // The platform log (Superadmin → Audit log): every action the
  // superadmin and the team record, in plain words (audit
  // 2026-12-17, M5). A new platform action adds its row here.
  maintenance_mode_toggle: "audit.saMaintenance",
  new_advanced_code: "audit.saAdvancedCode",
  disable_user: "audit.saDisableUser",
  enable_user: "audit.saEnableUser",
  reset_2fa: "audit.saReset2fa",
  force_password_reset: "audit.saPasswordReset",
  revoke_user_sessions: "audit.saSignOut",
  impersonate_user: "audit.saSignInAs",
  impersonation_ended: "audit.saSignInAsEnded",
  comp_plan: "audit.saComp",
  end_comp: "audit.saEndComp",
  create_store: "audit.saCreateStore",
  store_invite_sent: "audit.saInviteSent",
  store_invite_cancelled: "audit.saInviteCancelled",
  update_store: "audit.saUpdateStore",
  extend_trial: "audit.saExtendTrial",
  enable_store: "audit.saEnableStore",
  disable_store: "audit.saDisableStore",
  clear_retention: "audit.saClearRetention",
  restart_retention: "audit.saRestartRetention",
  bulk_extend_trial: "audit.saBulkTrial",
  bulk_enable: "audit.saBulkEnable",
  bulk_disable: "audit.saBulkDisable",
  credit_store: "audit.saCredit",
  freeze_store: "audit.saFreeze",
  unfreeze_store: "audit.saUnfreeze",
  email_store: "audit.saEmailStore",
  toggle_discount: "audit.saDiscount",
  create_store_role: "audit.saStoreRoleCreated",
  update_store_role: "audit.saStoreRoleChanged",
  delete_store_role: "audit.saStoreRoleDeleted",
  update_store_admin_role: "audit.saAdminRoleChanged",
  assign_store_role: "audit.saRoleGiven",
  unassign_store_role: "audit.saRoleTaken",
  delete_store_user: "audit.saStoreLoginDeleted",
  create_department_type: "audit.saDeptTypeCreated",
  update_department_type: "audit.saDeptTypeChanged",
  delete_department_type: "audit.saDeptTypeDeleted",
  create_department_type_group: "audit.saDeptGroupCreated",
  update_department_type_group: "audit.saDeptGroupChanged",
  delete_department_type_group: "audit.saDeptGroupDeleted",
  order_department_type_groups: "audit.saDeptGroupsOrdered",
  create_announcement: "audit.saAnnouncementPosted",
  toggle_announcement: "audit.saAnnouncementToggled",
  delete_announcement: "audit.saAnnouncementDeleted",
  set_feature_override: "audit.saSwitchSet",
  clear_feature_override: "audit.saSwitchCleared",
  staff_role_created: "audit.saTeamRoleCreated",
  staff_role_updated: "audit.saTeamRoleChanged",
  staff_role_deleted: "audit.saTeamRoleDeleted",
  staff_created: "audit.saTeamAdded",
  staff_updated: "audit.saTeamChanged",
  staff_deleted: "audit.saTeamDeleted",
  reply_support_ticket: "audit.saTicketAnswered",
  reopen_support_ticket: "audit.saTicketReopened",
  claim_support_ticket: "audit.saTicketClaimed",
  release_support_ticket: "audit.saTicketReleased",
  update_support_ticket: "audit.saTicketChanged",
  delete_register_files: "audit.saRegisterFilesDeleted",
  convert_owner_to_admin: "audit.saOwnerToAdmin",
  convert_support_to_staff: "audit.saSupportToTeam",
};

const TARGET_KEYS: Record<string, MessageKey> = {
  transfer: "audit.targetTransfer",
  daily_report: "audit.targetDailyReport",
  batch: "audit.targetBatch",
  bank_category: "audit.targetBankCategory",
  expense: "audit.targetExpense",
  expense_category: "audit.targetExpenseCategory",
  retail_pl_entry: "audit.targetRetailPlAmount",
  retail_pl_line: "audit.targetRetailPlLine",
  // The platform log's targets.
  store: "audit.targetStore",
  user: "audit.targetUser",
  staff: "audit.targetStaff",
  staff_role: "audit.targetStaffRole",
  support_ticket: "audit.targetTicket",
  announcement: "audit.targetAnnouncement",
  feature_flag: "audit.targetFeatureFlag",
  discount: "audit.targetDiscount",
  department_type: "audit.targetDepartmentType",
  department_type_group: "audit.targetDepartmentGroup",
  platform: "audit.targetPlatform",
};

/** Every action slug this list names, so the platform log's search
 *  can find a row by its words in the reader's language. */
export function auditActionsMatching(words: string): string[] {
  const needle = words.trim().toLowerCase();
  if (needle.length < 2) return [];
  return Object.keys(ACTION_KEYS).filter(
    (slug) => t(ACTION_KEYS[slug]).toLowerCase().includes(needle),
  );
}

/** An audit row's action slug in the reader's language. A slug the
 *  list doesn't know (a newer server) shows as sent. */
export function auditActionLabel(action: string): string {
  const key = Object.hasOwn(ACTION_KEYS, action) ? ACTION_KEYS[action] : undefined;
  return key ? t(key) : action;
}

/** An audit row's target type in the reader's language; unknown
 *  types show as sent. */
export function auditTargetLabel(target: string): string {
  const key = Object.hasOwn(TARGET_KEYS, target) ? TARGET_KEYS[target] : undefined;
  return key ? t(key) : target;
}

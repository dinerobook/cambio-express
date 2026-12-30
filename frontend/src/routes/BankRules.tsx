import { useMemo, useState } from "react";

import {
  applyRule,
  categoryLabels,
  deleteRule,
  reorderRules,
  switchBuiltinRule,
  toggleRule,
  useBankCategories,
  useBankRules,
  useBuiltinRules,
  useRefreshBank,
  type BankRuleRow,
} from "../api/bankSync";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { canAccess, canDo } from "../lib/access";
import { formatDate } from "../lib/datetime";
import { BankRuleForm } from "../components/BankRuleForm";
import { useSessionStatus } from "../api/account";
import { BankRuleSentence } from "../components/BankRuleSentence";
import { EXPENSE_CATEGORIES, canNameExpenses } from "../lib/expenses";
import { MONEY_SERVICES_MODULE } from "../lib/storeModules";
import { useHasMsb } from "../lib/useHasMsb";
import {
  describeAppliedRule, formValuesFromRule, ruleSentence,
} from "../lib/bankRules";
import {
  AppLink, Button, ButtonLink, Card, ConfirmDialog, DataTable, IconButton, Input,
  Modal, PageHeader, PageShell, Pill, RowActions, SectionTitle, Switch, Table,
  thStyle, tdStyle, useToast,
  type DataColumn,
} from "../components/ui";
import styles from "./BankRules.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { tn, useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import { fmtNumber } from "../lib/formatters";

// /app/bank/rules — the store's bank rules, Monarch-style: every
// rule reads as a sentence ("If description contains X and money
// out → Categorize as Check deposit, book it"), the list IS the
// evaluation order (first match wins), and the operator moves a
// rule up or down to change it. Create / edit happen in a modal
// built on the shared BankRuleForm, the same form the bank
// transactions page opens from a row. (The platform rule templates
// listed under it were removed, 2026-12-04: a store's rules are its
// own, made by the store or by the superadmin signed in as it.)

export default function BankRules() {
  const rules = useBankRules();
  const categories = useBankCategories();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const t = useT();
  const features = useSessionStatus().data?.features ?? [];
  const labels = useMemo(() => categoryLabels(categories.data), [categories.data]);

  const [q, setQ] = useState("");
  const refreshBank = useRefreshBank();
  const [editing, setEditing] = useState<
    BankRuleRow | "new" | null
  >(null);
  const [pendingDelete, setPendingDelete] = useState<BankRuleRow | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);

  const rows = rules.data?.rows ?? [];
  const shown = q.trim()
    ? rows.filter((r) => ruleSentence(r, labels).toLowerCase().includes(q.trim().toLowerCase()))
    : rows;
  const canReorder = canDo("bank_sync.update") && !q.trim();

  async function handleToggle(r: BankRuleRow) {
    setBusyId(r.id);
    try {
      await toggleRule(r.id, !r.enabled);
      await rules.refetch();
      toast({ message: r.enabled ? t("rules.disabled") : t("rules.enabledToast"), tone: "success" });
    } catch (e) {
      toastApiError(e, t("rules.updateFailed"));
    } finally {
      setBusyId(null);
    }
  }

  async function handleApply(r: BankRuleRow) {
    setBusyId(r.id);
    try {
      const resp = await applyRule(r.id);
      refreshBank();
      await rules.refetch();
      toast({ message: `${t("rules.applied")}${describeAppliedRule(resp.applied)}`, tone: "success" });
    } catch (e) {
      toastApiError(e, t("rules.applyFailed"));
    } finally {
      setBusyId(null);
    }
  }

  async function move(r: BankRuleRow, delta: -1 | 1) {
    const idx = rows.findIndex((x) => x.id === r.id);
    const to = idx + delta;
    if (idx < 0 || to < 0 || to >= rows.length) return;
    const ids = rows.map((x) => x.id);
    [ids[idx], ids[to]] = [ids[to], ids[idx]];
    setBusyId(r.id);
    try {
      await reorderRules(ids);
      await rules.refetch();
    } catch (e) {
      toastApiError(e, t("rules.reorderFailed"));
    } finally {
      setBusyId(null);
    }
  }

  async function doDelete() {
    if (!pendingDelete) return;
    setDeleteBusy(true);
    try {
      await deleteRule(pendingDelete.id);
      await rules.refetch();
      setPendingDelete(null);
      toast({ message: t("rules.deleted"), tone: "success" });
    } catch (e) {
      // Keep the prompt open so the operator can retry or cancel; a
      // bare rejection here used to vanish as an unhandled promise.
      toastApiError(e, t("rules.deleteFailed"));
    } finally {
      setDeleteBusy(false);
    }
  }

  // Built during render so the headings follow a language switch.
  function ruleColumns(): DataColumn<BankRuleRow>[] {
    return [
      {
        key: "order", header: t("rules.colOrder"), label: "",
        render: (r) => {
          const i = shown.indexOf(r);
          return canReorder ? (
            <div className={styles.order}>
              <IconButton
                size="sm" tone="ghost" title={t("rules.moveUp")}
                disabled={i === 0 || busyId != null}
                onClick={() => { void move(r, -1); }}
              >
                <ArrowIcon dir="up" />
              </IconButton>
              <span className={styles.orderNum}>{i + 1}</span>
              <IconButton
                size="sm" tone="ghost" title={t("rules.moveDown")}
                disabled={i === shown.length - 1 || busyId != null}
                onClick={() => { void move(r, 1); }}
              >
                <ArrowIcon dir="down" />
              </IconButton>
            </div>
          ) : (
            <span className={styles.orderNum}>{i + 1}</span>
          );
        },
      },
      {
        key: "rule", header: t("rules.colRule"),
        render: (r) => (
          <div className={styles.sentence}>
            <BankRuleSentence
              rule={r}
              target={labels.get(r.target_kind) ?? r.target_kind}
              off={!r.enabled}
            />
            <div className={styles.meta}>
              {r.description && <span className={styles.name}>{r.description}</span>}
              <span>
                {tn("rules.matches", r.match_count, fmtNumber)}
                {r.account_filter_label ? ` · ${r.account_filter_label}` : ""}
              </span>
            </div>
          </div>
        ),
      },
      {
        key: "actions", header: "", label: "", align: "right",
        render: (r) => (
          <RowActions
            title={r.description || r.desc_match_value || t("rules.rule")}
            actions={[
              {
                label: t("rules.applyNow"), perm: "bank_sync.update",
                busy: busyId === r.id, disabled: !r.enabled,
                onClick: () => handleApply(r),
              },
              {
                label: r.enabled ? t("rules.disable") : t("rules.enable"), perm: "bank_sync.update",
                busy: busyId === r.id,
                onClick: () => handleToggle(r),
              },
              {
                label: t("rules.delete"), tone: "danger", perm: "bank_sync.delete",
                onClick: () => setPendingDelete(r),
              },
            ]}
          />
        ),
      },
    ];
  }

  return (
    <PageShell gap="1.25rem">
      <PageCrumbs />

      <PageHeader
        title={navWord("Bank & rules")}
        tip={t(useHasMsb() ? "rules.subtitle" : "rules.subtitleShop")}
        actions={
          <div className={styles.headerActions}>
            <ButtonLink to="/bank-transactions" tone="secondary">
              {navWord("Reconcile")}
            </ButtonLink>
            {/* Each business has its own list (owner, 2026-12-30). */}
            {features.includes(MONEY_SERVICES_MODULE) && (
              <ButtonLink to="/account/categories" tone="secondary">
                {t("rules.plCategories")}
              </ButtonLink>
            )}
            {features.includes("module_day_close") && canNameExpenses() && (
              <ButtonLink to={EXPENSE_CATEGORIES} tone="secondary">
                {t("coa.tab.categories")}
              </ButtonLink>
            )}
            <Button perm="bank_sync.create" onClick={() => setEditing("new")}>
              {t("rules.newRule")}
            </Button>
          </div>
        }
      />

      <BankOwnRules />

      <Card>
        <SectionTitle>{t("rules.yourRules")}</SectionTitle>
        <DataTable
          toolbar={(
            <>
              <span className={styles.count}>
                {tn("rules.count", rows.length, fmtNumber)}
              </span>
              <Input
                type="search"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder={t("rules.searchPh")}
                aria-label={t("rules.searchAria")}
              />
            </>
          )}
          columns={ruleColumns()}
          rows={rules.isLoading || rules.isError ? undefined : shown}
          rowKey={(r) => r.id}
          // The row opens its rule (UI-STANDARDS §7 "Opening a row").
          onRowClick={canDo("bank_sync.update") ? (r) => setEditing(r) : undefined}
          rowLabel={(r) => t("common.openNamed", {
            name: r.description || r.desc_match_value || t("rules.rule"),
          })}
          rowClassName={(r) => (r.enabled ? undefined : styles.ruleDisabled)}
          isLoading={rules.isLoading}
          isError={rules.isError}
          errorMessage={t("rules.loadFailed")}
          onRetry={() => { void rules.refetch(); }}
          emptyTitle={rows.length === 0 ? t("rules.emptyTitle") : t("rules.noMatch")}
          emptyBody={rows.length === 0 ? t("rules.emptyBody") : undefined}
        />
      </Card>

      <Modal
        open={editing != null}
        onClose={() => setEditing(null)}
        title={
          editing === "new" ? t("rules.newTitle") : t("rules.editTitle")
        }
        size="lg"
      >
        {editing != null && (
          <BankRuleForm
            key={editing === "new" ? "new" : editing.id}
            editingId={editing === "new" ? null : editing.id}
            initial={editing === "new" ? undefined : formValuesFromRule(editing)}
            onCancel={() => setEditing(null)}
            onSaved={async (resp, mode) => {
              setEditing(null);
              refreshBank();
              await rules.refetch();
              toast({
                message: mode === "edit"
                  ? t("rules.updated")
                  : `${t("rules.created")}${describeAppliedRule(resp.applied)}`,
                tone: "success",
              });
            }}
          />
        )}
      </Modal>

      <ConfirmDialog
        open={pendingDelete != null}
        title={t("rules.deleteTitle")}
        message={t("rules.deleteBody", {
          rule: pendingDelete ? ruleSentence(pendingDelete, labels) : "",
        })}
        confirmLabel={t("rules.delete")}
        confirmTone="danger"
        busy={deleteBusy}
        onConfirm={() => { void doDelete(); }}
        onCancel={() => setPendingDelete(null)}
      />
    </PageShell>
  );
}

/** The bank the store's money services run through and its own rules
 *  (owner, 2026-12-18, Q26): each one on or off, nothing else. The
 *  bank itself is picked in Settings → Money services; the superadmin
 *  keeps each bank's rules (System → Banks). */
function BankOwnRules() {
  const t = useT();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const builtin = useBuiltinRules();
  // A shop has no page to pick the bank on, and no "MSB account".
  const msb = useHasMsb();
  const none = msb ? "rules.bankIntroNone" : "rules.bankIntroShop";
  const oneAccount = msb ? "rules.bankMsbOnly" : "rules.bankOneAccount";
  const [busy, setBusy] = useState<string | null>(null);
  const data = builtin.data;
  if (!data) return null;
  const canEdit = canDo("bank_sync.update");

  async function flip(words: string, on: boolean) {
    setBusy(words);
    try {
      await switchBuiltinRule(words, on);
      await builtin.refetch();
      toast({ message: on ? t("rules.bankOn") : t("rules.bankOff"), tone: "success" });
    } catch (e) {
      toastApiError(e, t("rules.updateFailed"));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <SectionTitle>
        {data.picked
          ? t("rules.bankTitle", { name: data.bank_name })
          : t("rules.bankTitleNone")}
      </SectionTitle>
      <p>
        {data.picked ? t("rules.bankIntro") : t(none)}
        {data.since && <> {t("rules.bankSince", { date: formatDate(data.since) })}</>}
        {canAccess("/settings/money-services") && (
          <> <AppLink to="/settings/money-services">{t("rules.bankChange")}</AppLink></>
        )}
      </p>
      {data.rules.length === 0 ? (
        <p>{t("rules.bankNone")}</p>
      ) : (
        <Table>
          <thead>
            <tr>
              <th style={thStyle}>{t("rules.bankWords")}</th>
              <th style={thStyle}>{t("rules.bankWhere")}</th>
              <th style={thStyle}>{t("rules.bankOnCol")}</th>
            </tr>
          </thead>
          <tbody>
            {data.rules.map((r) => (
              <tr key={r.words}>
                <td style={tdStyle}>{r.words}</td>
                <td style={tdStyle}>
                  {t(r.msb_only ? oneAccount : "rules.bankAnyAccount")}
                </td>
                <td style={tdStyle}>
                  <Switch
                    checked={r.on ?? true}
                    disabled={!canEdit || busy === r.words}
                    onChange={(next) => { void flip(r.words, next); }}
                    aria-label={t("rules.bankSwitch", { words: r.words })}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {data.transfer_words.length > 0 && (
        <p>
          {t("rules.bankTransfers")}{" "}
          {data.transfer_words.map((w) => <Pill key={w} tone="neutral">{w}</Pill>)}
        </p>
      )}
    </Card>
  );
}

function ArrowIcon({ dir }: { dir: "up" | "down" }) {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      {dir === "up" ? <path d="M12 19V5M5 12l7-7 7 7" /> : <path d="M12 5v14M19 12l-7 7-7-7" />}
    </svg>
  );
}

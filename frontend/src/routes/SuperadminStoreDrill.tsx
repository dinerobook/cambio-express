import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  compStore, creditStore, emailStore, endComp, extendTrial, freezeStore,
  toggleStoreActive, unfreezeStore, useStoreFeatures,
  useStoreMembers, assignStoreRole, createStoreRole, deleteStoreRole,
  updateStoreRole, useStoreRoles, unassignStoreRole,
  deleteStoreUser, cancelStoreInvite, sendStoreInvite, storeInvitesKey,
  useSuperadminStoreInvites, saveStoreAdminRole, storeAdminRoleKey,
  useStoreAdminRole, type StoreAdminRole,
  type StoreFeatureRow, type StoreRole,
} from "../api/superadmin";
import { roleLabel } from "../api/roles";
import { billingCycleLabel, planLabel, planTone } from "../api/billing";
import { RolePill } from "../components/RolePill";
import { clearStoreOverride, setStoreOverride } from "../api/featureFlags";
import { allowCheckComputerMove, useStoreCheckComputer } from "../api/checkCashing";
import { canDo } from "../lib/access";
import { startImpersonation } from "../lib/impersonation";
import { againBody, type StoreInviteRow } from "../api/invites";
import { InviteModal } from "../components/InviteModal";
import { InviteTable } from "../components/StoreInvites";
import {
  InfoTip,
  Accordion, Alert, Button, Card, ConfirmDialog, DataTable, EmptyState,
  ErrorState, Field, Input, KpiCard, KpiGrid, Loading, Modal, MoneyInput,
  PageHeader, PageShell, Pill, RowActions, Section, Select,
  Switch, TabsBar, TabsButton, Textarea, useToast,
  ModalActions, type DataColumn,
} from "../components/ui";
import { t as translate, tn, tNodes, useT, type MessageKey } from "../i18n";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { formatDate } from "../lib/datetime";
import { looksLikeEmail } from "../lib/loginFields";
import { signInNames } from "../lib/signInNames";
import styles from "./SuperadminStoreDrill.module.css";
import { CHECK_DESK_FLAG } from "../components/navConfig";
import { PageCrumbs } from "../components/PageCrumbs";
import { StoreFormModal } from "../components/StoreFormModal";
import {
  PermissionMatrixTable, actionLabel, resourceLabel,
} from "../components/PermissionMatrixTable";
import {
  adminBoxes, areasWithBoxes, onlyAllowed, toggleMatrixCell,
} from "../lib/permissions";
import { STORE_MODULE_GROUPS, storeModuleOf } from "../lib/storeModules";
import type { components } from "../api/openapi";

type DrillData = components["schemas"]["SuperadminStoreDrillResponse"];

// get_trial_status() values. One the SPA doesn't list shows as sent.
const TRIAL_STATUS_KEYS: Record<string, MessageKey> = {
  exempt: "saDrill.trial.exempt",
  active: "saDrill.trial.active",
  expiring_soon: "saDrill.trial.expiring_soon",
  grace: "saDrill.trial.grace",
  expired: "saDrill.trial.expired",
};
function trialStatusLabel(status: string): string {
  return Object.hasOwn(TRIAL_STATUS_KEYS, status)
    ? translate(TRIAL_STATUS_KEYS[status]) : status;
}

function useStoreDrill(storeId: number | undefined) {
  return useQuery<DrillData>({
    enabled: canDo("sa_stores.read") && storeId != null,
    queryKey: ["superadmin", "store-drill", storeId],
    queryFn: () => api<DrillData>(`/api/v2/superadmin/stores/${storeId}/drill`),
  });
}

// The page's tabs (owner, 2026-12-04, roles plan part 7: "Overview,
// Modules & permissions, Roles, Users, Billing"), in the URL
// (?tab=roles) so one can be linked. Overview has no parameter; the
// old ?tab=team opens Users.
const TABS = ["overview", "modules", "roles", "users", "billing"] as const;
type DrillTab = typeof TABS[number];
const TAB_LABEL: Record<DrillTab, MessageKey> = {
  overview: "saDrill.tabOverview",
  modules: "saDrill.tabModules",
  roles: "saDrill.tabRoles",
  users: "saDrill.tabUsers",
  billing: "saDrill.tabBilling",
};

// Roles shows only to whoever may read a store's roles: no access,
// no control (UI-STANDARDS §8).
function shownTabs(): DrillTab[] {
  return TABS.filter((k) => k !== "roles" || canDo("sa_store_permissions.read"));
}

function tabFrom(value: string | null): DrillTab {
  const want = value === "team" ? "users" : value;
  return shownTabs().find((k) => k === want) ?? "overview";
}


export default function SuperadminStoreDrill() {
  const params = useParams<{ id: string }>();
  const storeId = params.id ? Number(params.id) : undefined;
  const [search, setSearch] = useSearchParams();
  const tab = tabFrom(search.get("tab"));
  function pickTab(next: DrillTab) {
    setSearch((prev) => {
      const n = new URLSearchParams(prev);
      if (next === "overview") n.delete("tab");
      else n.set("tab", next);
      n.delete("module"); // the old per-module tabs' parameter
      return n;
    }, { replace: true });
  }
  const { data, isLoading, isError, error, refetch } = useStoreDrill(storeId);
  const qc = useQueryClient();
  // A change made here shows on every platform page that lists the
  // store (Stores, Users, the dashboard, Billing), not only this one
  // (audit 2026-12-17 S8): every key under "superadmin".
  const refreshAll = () => { void qc.invalidateQueries({ queryKey: ["superadmin"] }); };
  const t = useT();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const [editing, setEditing] = useState(false);
  const [showEmail, setShowEmail] = useState(false);
  const [emailSubject, setEmailSubject] = useState("");
  const [emailBody, setEmailBody] = useState("");
  const [emailBusy, setEmailBusy] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [emailTried, setEmailTried] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [showCredit, setShowCredit] = useState(false);
  const [creditAmount, setCreditAmount] = useState(0);
  const [creditReason, setCreditReason] = useState("");
  const [creditBusy, setCreditBusy] = useState(false);
  const [creditError, setCreditError] = useState<string | null>(null);
  const [showFreeze, setShowFreeze] = useState(false);
  const [freezeReason, setFreezeReason] = useState("");
  const [freezeBusy, setFreezeBusy] = useState(false);
  const [freezeError, setFreezeError] = useState<string | null>(null);
  const [trialDays, setTrialDays] = useState("14");
  const [showComp, setShowComp] = useState(false);
  const [compPlan, setCompPlan] = useState<"basic" | "pro">("pro");
  const [compReason, setCompReason] = useState("");
  const [compBusy, setCompBusy] = useState(false);
  const [compError, setCompError] = useState<string | null>(null);

  // End comp and Disable store change what the store's people can
  // do (billing resumes / everyone is locked out), so both ask first.
  // A refusal shows inside the dialog.
  const [pending, setPending] = useState<"end-comp" | "disable" | null>(null);
  const [pendingError, setPendingError] = useState<string | null>(null);

  function ask(which: "end-comp" | "disable") {
    setPendingError(null);
    setPending(which);
  }

  async function runPending(id: number) {
    if (pending == null) return;
    setActionBusy(true);
    setPendingError(null);
    try {
      if (pending === "end-comp") {
        const res = await endComp(id);
        toast({
          message: res.stripe_resumed
            ? t("saDrill.compEndedResumed", { plan: planLabel(res.plan) })
            : t("saDrill.compEnded", { plan: planLabel(res.plan) }),
          tone: "success",
        });
      } else {
        await toggleActiveNow(id);
      }
      setPending(null);
      refreshAll();
    } catch (e) {
      setPendingError(apiErrorMessage(
        e, pending === "end-comp"
          ? t("saDrill.endCompFailed") : t("saDrill.disableFailed"),
      ));
    } finally { setActionBusy(false); }
  }

  async function toggleActiveNow(id: number) {
    const res = await toggleStoreActive(id);
    toast({
      message: res.is_active ? t("saDrill.enabled") : t("saDrill.disabled"),
      tone: "success",
    });
  }

  async function doExtendTrial(id: number) {
    setActionBusy(true);
    try {
      const res = await extendTrial(id, { days: Number(trialDays) });
      toast({
        message: t("saDrill.trialEnds", {
          date: formatDate(res.trial_ends_at),
          status: trialStatusLabel(res.trial_status),
        }),
        tone: "success",
      });
      refreshAll();
    } catch (e) {
      toastApiError(e, t("saDrill.extendFailed"));
    } finally { setActionBusy(false); }
  }

  async function doImpersonate(userId: number) {
    setActionBusy(true);
    try {
      await startImpersonation(userId);
    } catch (e) {
      toastApiError(e, t("saDrill.impersonateFailed"));
      setActionBusy(false);
    }
  }

  async function doUnfreeze(id: number) {
    setActionBusy(true);
    try {
      await unfreezeStore(id);
      toast({ message: t("saDrill.unfrozen"), tone: "success" });
      refreshAll();
    } catch (e) {
      toastApiError(e, t("saDrill.unfreezeFailed"));
    } finally { setActionBusy(false); }
  }

  return (
    <PageShell gap="1.25rem">
      <PageCrumbs current={data?.store.name || t("saDrill.storeN", { id: String(storeId) })} />

      {isLoading && <Loading />}
      {isError && (
        <ErrorState
          message={apiErrorMessage(error, t("saDrill.loadFailed"))}
          onRetry={() => { void refetch(); }}
        />
      )}

      {data && (
        <>
          {/* The header keeps what acts on the whole store; money
              (comp, credit, trial) lives on the Billing tab. */}
          <PageHeader
            title={data.store.name}
            subtitle={data.store.slug}
            actions={(
              <div className={styles.actions}>
                <Button
                  tone="secondary" size="sm" perm="sa_store_email.update"
                  onClick={() => setShowEmail(true)}
                >
                  {t("saDrill.emailAdmin")}
                </Button>
                <Button
                  tone="secondary" size="sm" perm="sa_stores.update"
                  onClick={() => setEditing(true)}
                >
                  {t("common.edit")}
                </Button>
                {data.store.frozen ? (
                  <Button
                    tone="secondary" size="sm" busy={actionBusy}
                    perm="sa_store_freeze.update"
                    onClick={() => { void doUnfreeze(data.store.id); }}
                  >
                    {t("saDrill.unfreeze")}
                  </Button>
                ) : (
                  <Button
                    tone="danger" size="sm" perm="sa_store_freeze.update"
                    onClick={() => { setShowFreeze(true); setFreezeError(null); }}
                  >
                    {t("saDrill.freeze")}
                  </Button>
                )}
                <Button
                  tone="secondary" size="sm"
                  busy={actionBusy} perm="sa_store_active.update"
                  onClick={async () => {
                    // Disabling locks every user out: confirm first.
                    // Enabling gives access back and runs at once.
                    if (data.store.is_active) { ask("disable"); return; }
                    setActionBusy(true);
                    try {
                      await toggleActiveNow(data.store.id);
                      refreshAll();
                    } catch (e) {
                      toastApiError(e, t("saDrill.enableFailed"));
                    } finally { setActionBusy(false); }
                  }}
                >
                  {data.store.is_active ? t("saDrill.disable") : t("saDrill.enable")}
                </Button>
              </div>
            )}
          />
          {editing && (
            <StoreFormModal storeId={data.store.id} onClose={() => setEditing(false)} />
          )}

          {data.store.frozen && (
            <Alert tone="warning">
              {tNodes("saDrill.frozenAlert", { frozen: <strong>{t("saDrill.frozenWord")}</strong> })}
              {data.store.frozen_reason ? t("saDrill.reason", { reason: data.store.frozen_reason }) : ""}
              {data.store.frozen_at ? t("saDrill.since", { date: formatDate(data.store.frozen_at) }) : ""}
            </Alert>
          )}

          {data.store.comped && (
            <Alert tone="info">
              {tNodes("saDrill.compedAlert", {
                comped: <strong>{t("saDrill.compedWord")}</strong>,
                plan: planLabel(data.store.plan),
              })}
              {data.store.comped_at ? t("saDrill.compedSince", { date: formatDate(data.store.comped_at) }) : ""}
              {data.store.stripe_customer_id ? t("saDrill.stripePaused") : ""}
              {data.store.comp_reason ? t("saDrill.reason", { reason: data.store.comp_reason }) : ""}
            </Alert>
          )}

          <TabsBar>
            {shownTabs().map((key) => (
              <TabsButton key={key} active={tab === key} onClick={() => pickTab(key)}>
                {t(TAB_LABEL[key])}
              </TabsButton>
            ))}
          </TabsBar>

          {tab === "overview" && (
            <div className={styles.tabBody}>
              <StoreOverviewKpis data={data} />
              <Section title={t("saDrill.storeInfo")}>
                <Card>
                  <div className={styles.infoGrid}>
                    <InfoRow label={t("common.email")} value={data.store.email || "—"} />
                    <InfoRow label={t("common.phone")} value={data.store.phone || "—"} />
                    <InfoRow label={t("saDrill.address")} value={data.store.address || "—"} />
                    <InfoRow label={t("saDrill.created")} value={formatDate(data.store.created_at)} />
                  </div>
                </Card>
              </Section>
            </div>
          )}
          {tab === "modules" && <StoreModulesSection storeId={data.store.id} />}
          {tab === "roles" && <StoreRolesTab storeId={data.store.id} team={data.team} />}
          {tab === "users" && (
            <StoreUsersTab
              storeId={data.store.id}
              team={data.team}
              signInBusy={actionBusy}
              onSignInAs={(id) => { void doImpersonate(id); }}
            />
          )}
          {tab === "billing" && (
            <div className={styles.tabBody}>
              <Section
                title={t("saDrill.planBilling")}
                actions={(
                  <div className={styles.actions}>
                    {data.store.comped ? (
                      <Button
                        tone="secondary" size="sm"
                        busy={actionBusy} disabled={actionBusy}
                        perm="sa_store_plan.update"
                        onClick={() => ask("end-comp")}
                      >
                        {t("saDrill.endComp")}
                      </Button>
                    ) : (
                      <Button
                        tone="secondary" size="sm" perm="sa_store_plan.update"
                        onClick={() => { setShowComp(true); setCompError(null); }}
                      >
                        {t("saDrill.compPlan")}
                      </Button>
                    )}
                    {/* A credit goes on the store's Stripe balance: a
                        store with no Stripe customer has none to give
                        it to (the server would refuse, audit S13). */}
                    {data.store.stripe_customer_id && (
                      <Button
                        tone="secondary" size="sm" perm="sa_store_credit.update"
                        onClick={() => { setShowCredit(true); setCreditError(null); }}
                      >
                        {t("saDrill.credit")}
                      </Button>
                    )}
                  </div>
                )}
              >
                <Card>
                  <div className={styles.infoGrid}>
                    <InfoRow
                      label={t("saStores.colPlan")}
                      value={data.store.comped
                        ? t("saDrill.planComp", { plan: planLabel(data.store.plan) })
                        : planLabel(data.store.plan)}
                    />
                    <InfoRow label={t("saDrill.billingCycle")} value={data.store.billing_cycle ? billingCycleLabel(data.store.billing_cycle) : "—"} />
                    <InfoRow label={t("saDrill.trialStatus")} value={trialStatusLabel(data.store.trial_status)} />
                    {data.store.trial_ends_at && (
                      <InfoRow label={t("saDrill.trialEndsLabel")} value={formatDate(data.store.trial_ends_at)} />
                    )}
                    {data.store.canceled_at && (
                      <InfoRow label={t("saDrill.cancelled")} value={formatDate(data.store.canceled_at)} />
                    )}
                    {data.store.stripe_customer_id && (
                      <InfoRow label={t("saDrill.stripeCustomer")} value={data.store.stripe_customer_id} />
                    )}
                  </div>
                </Card>
              </Section>
              {data.store.plan !== "basic" && data.store.plan !== "pro"
                && canDo("sa_store_trial.update") && (
                <Section title={t("saDrill.trialExtension")}>
                  <Card>
                    <div className={styles.trialControl}>
                      <Select
                        aria-label={t("saDrill.trialExtension")}
                        value={trialDays}
                        onChange={(e) => setTrialDays(e.target.value)}
                        disabled={actionBusy}
                      >
                        {[7, 14, 30, 60, 90].map((d) => (
                          <option key={d} value={String(d)}>{t("saDrill.plusDays", { days: String(d) })}</option>
                        ))}
                      </Select>
                      <Button
                        tone="secondary" size="sm"
                        busy={actionBusy} disabled={actionBusy}
                        onClick={() => { void doExtendTrial(data.store.id); }}
                      >
                        {t("saDrill.extendTrial")}
                      </Button>
                    </div>
                  </Card>
                </Section>
              )}
            </div>
          )}
        </>
      )}

      <Modal
        open={showComp}
        title={t("saDrill.compTitle", { name: data?.store.name ?? t("saDrill.storeFallback") })}
        onClose={() => { setShowComp(false); setCompError(null); }}
      >
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!storeId) return;
            setCompBusy(true);
            setCompError(null);
            try {
              const res = await compStore(storeId, { plan: compPlan, reason: compReason.trim() });
              toast({
                message: res.stripe_paused
                  ? t("saDrill.compedStripe", { plan: planLabel(res.plan) })
                  : t("saDrill.comped", { plan: planLabel(res.plan) }),
                tone: "success",
              });
              setShowComp(false);
              setCompReason("");
              refreshAll();
            } catch (err) {
              setCompError(apiErrorMessage(err, t("saDrill.compFailed")));
            } finally {
              setCompBusy(false);
            }
          }}
          style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
        >
          <p style={{ fontSize: "0.85rem", color: "var(--db-text-muted)", margin: 0 }}>
            {t("saDrill.compLead")}
            <InfoTip text={t("saDrill.compTip")} />
          </p>
          <Field label={t("saStores.colPlan")}>
            <Select
              value={compPlan}
              onChange={(e) => setCompPlan(e.target.value === "basic" ? "basic" : "pro")}
            >
              <option value="pro">{planLabel("pro")}</option>
              <option value="basic">{planLabel("basic")}</option>
            </Select>
          </Field>
          <Field label={t("saDrill.reasonOptional")}>
            <Input
              type="text" value={compReason}
              onChange={(e) => setCompReason(e.target.value)}
              placeholder={t("saDrill.compPlaceholder")}
              maxLength={200}
            />
          </Field>
          {compError && <Alert tone="error">{compError}</Alert>}
          <ModalActions>
            <Button
              tone="secondary" type="button"
              onClick={() => { setShowComp(false); setCompError(null); }}
            >
              {t("common.cancel")}
            </Button>
            <Button type="submit" busy={compBusy} disabled={compBusy}>
              {compBusy ? t("saDrill.applying") : t("saDrill.compThis")}
            </Button>
          </ModalActions>
        </form>
      </Modal>

      <Modal
        open={showEmail}
        title={t("saDrill.emailTitle", { name: data?.store.name ?? t("saDrill.storeFallback") })}
        onClose={() => { setShowEmail(false); setEmailError(null); }}
      >
        <form
          noValidate
          onSubmit={async (e) => {
            e.preventDefault();
            // A blank subject or message says so under its box (audit
            // 2026-12-17 S14: Send used to do nothing).
            setEmailTried(true);
            if (!storeId || !emailSubject.trim() || !emailBody.trim()) return;
            setEmailBusy(true);
            setEmailError(null);
            try {
              const res = await emailStore(storeId, emailSubject.trim(), emailBody.trim());
              toast({ message: tn("saDrill.sent", res.total, fmtNumber), tone: "success" });
              setShowEmail(false);
              setEmailSubject("");
              setEmailBody("");
              setEmailTried(false);
            } catch (err) {
              setEmailError(apiErrorMessage(err, t("saDrill.sendFailed")));
            } finally {
              setEmailBusy(false);
            }
          }}
          style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
        >
          <Field
            label={t("saDrill.subject")} required
            error={emailTried && !emailSubject.trim() ? t("saDrill.subjectNeeded") : undefined}
          >
            <Input
              type="text" value={emailSubject}
              onChange={(e) => setEmailSubject(e.target.value)}
              placeholder={t("saDrill.subjectPh")}
              maxLength={200} required
            />
          </Field>
          <Field
            label={t("saDrill.message")} required
            error={emailTried && !emailBody.trim() ? t("saDrill.messageNeeded") : undefined}
          >
            <Textarea
              value={emailBody}
              onChange={(e) => setEmailBody(e.target.value)}
              placeholder={t("saDrill.messagePh")}
              rows={5} maxLength={5000} required
            />
          </Field>
          {emailError && <Alert tone="error">{emailError}</Alert>}
          <ModalActions>
            <Button
              tone="secondary"
              onClick={() => { setShowEmail(false); setEmailError(null); }}
              type="button"
            >
              {t("common.cancel")}
            </Button>
            <Button type="submit" busy={emailBusy} disabled={emailBusy}>
              {emailBusy ? t("saDrill.sending") : t("saDrill.sendEmail")}
            </Button>
          </ModalActions>
        </form>
      </Modal>

      <Modal
        open={showFreeze}
        title={t("saDrill.freezeTitle", { name: data?.store.name ?? t("saDrill.storeFallback") })}
        onClose={() => { setShowFreeze(false); setFreezeError(null); }}
      >
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!storeId) return;
            setFreezeBusy(true);
            setFreezeError(null);
            try {
              await freezeStore(storeId, freezeReason.trim());
              toast({ message: t("saDrill.frozen"), tone: "success" });
              setShowFreeze(false);
              setFreezeReason("");
              refreshAll();
            } catch (err) {
              setFreezeError(apiErrorMessage(err, t("saDrill.freezeFailed")));
            } finally {
              setFreezeBusy(false);
            }
          }}
          style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
        >
          <p style={{ fontSize: "0.85rem", color: "var(--db-text-muted)", margin: 0 }}>
            {t("saDrill.freezeLead")}
            <InfoTip text={t("saDrill.freezeTip")} />
          </p>
          <Field label={t("saDrill.reasonOptional")}>
            <Input
              type="text" value={freezeReason}
              onChange={(e) => setFreezeReason(e.target.value)}
              placeholder={t("saDrill.freezePh")}
              maxLength={200}
            />
          </Field>
          {freezeError && <Alert tone="error">{freezeError}</Alert>}
          <ModalActions>
            <Button
              tone="secondary" type="button"
              onClick={() => { setShowFreeze(false); setFreezeError(null); }}
            >
              {t("common.cancel")}
            </Button>
            <Button type="submit" tone="danger" busy={freezeBusy} disabled={freezeBusy}>
              {freezeBusy ? t("saDrill.freezing") : t("saDrill.freezeStore")}
            </Button>
          </ModalActions>
        </form>
      </Modal>

      <Modal
        open={showCredit}
        title={t("saDrill.creditTitle", { name: data?.store.name ?? t("saDrill.storeFallback") })}
        onClose={() => { setShowCredit(false); setCreditError(null); }}
      >
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!storeId) return;
            // Dollars → cents. Round to the nearest cent so a
            // "12.5" input becomes 1250, not 1249.9999.
            const cents = Math.round(creditAmount * 100);
            if (!Number.isFinite(cents) || cents <= 0) {
              setCreditError(t("saDrill.creditMin"));
              return;
            }
            // The cap the old number input enforced with max="5000".
            if (cents > 500_000) {
              setCreditError(t("saDrill.creditCap"));
              return;
            }
            setCreditBusy(true);
            setCreditError(null);
            try {
              const res = await creditStore(storeId, cents, creditReason.trim());
              toast({
                message: t("saDrill.credited", {
                  amount: fmtMoney2(res.amount_cents / 100),
                  name: data?.store.name ?? t("saDrill.storeFallback"),
                }),
                tone: "success",
              });
              setShowCredit(false);
              setCreditAmount(0);
              setCreditReason("");
              refreshAll();
            } catch (err) {
              setCreditError(apiErrorMessage(err, t("saDrill.creditFailed")));
            } finally {
              setCreditBusy(false);
            }
          }}
          style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
        >
          <p style={{ fontSize: "0.85rem", color: "var(--db-text-muted)", margin: 0 }}>
            {t("saDrill.creditLead")}
            <InfoTip text={t("saDrill.creditTip")} />
          </p>
          <MoneyInput
            label={t("saDrill.amountUsd")}
            value={creditAmount}
            onChange={setCreditAmount}
            placeholder="50.00"
            required
            fullWidth
          />
          <Field label={t("saDrill.reasonOptional")}>
            <Input
              type="text" value={creditReason}
              onChange={(e) => setCreditReason(e.target.value)}
              placeholder={t("saDrill.creditPh")}
              maxLength={200}
            />
          </Field>
          {creditError && <Alert tone="error">{creditError}</Alert>}
          <ModalActions>
            <Button
              tone="secondary" type="button"
              onClick={() => { setShowCredit(false); setCreditError(null); }}
            >
              {t("common.cancel")}
            </Button>
            <Button type="submit" busy={creditBusy} disabled={creditBusy}>
              {creditBusy ? t("saDrill.issuing") : t("saDrill.issueCredit")}
            </Button>
          </ModalActions>
        </form>
      </Modal>
      <ConfirmDialog
        open={pending != null && data != null}
        title={pending === "end-comp"
          ? t("saDrill.endCompTitle") : t("saDrill.disableTitle")}
        message={pending === "end-comp"
          ? t("saDrill.endCompMsg", { name: data?.store.name ?? t("saDrill.theStore") })
          : t("saDrill.disableMsg", { name: data?.store.name ?? t("saDrill.storeFallback") })}
        confirmLabel={pending === "end-comp" ? t("saDrill.endComp") : t("saDrill.disableStore")}
        confirmTone="danger"
        busy={actionBusy}
        error={pendingError}
        onConfirm={() => { if (data) void runPending(data.store.id); }}
        onCancel={() => setPending(null)}
      />
    </PageShell>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className={styles.infoRow}>
      <span className={styles.infoLabel}>{label}</span>
      <span className={styles.infoValue}>{value}</span>
    </div>
  );
}

/** Overview: the store at a glance. People counts its own logins
 *  and, for whoever may see them, the people from other stores. */
function StoreOverviewKpis({ data }: { data: DrillData }) {
  const t = useT();
  const features = useStoreFeatures(data.store.id);
  const members = useStoreMembers(canDo("sa_users.read") ? data.store.id : undefined);
  const rows = features.data?.rows ?? [];
  const on = rows.filter((r) => r.effective).length;
  const people = data.team.length + (members.data?.rows.length ?? 0);
  return (
    <KpiGrid>
      <KpiCard label={t("saStores.colPlan")} value={
        <Pill tone={planTone(data.store.plan)}>
          {data.store.comped
            ? t("saDrill.planComp", { plan: planLabel(data.store.plan) })
            : planLabel(data.store.plan)}
        </Pill>
      } />
      <KpiCard label={t("common.status")} value={data.store.is_active ? t("common.active") : t("common.inactive")} tone={data.store.is_active ? "positive" : "muted"} />
      <KpiCard label={t("saDrill.people")} value={fmtNumber(people)} />
      <KpiCard
        label={t("saDrill.modulesOnKpi")}
        value={features.data
          ? t("saDrill.modulesOn", { on: fmtNumber(on), total: fmtNumber(rows.length) })
          : "—"}
      />
    </KpiGrid>
  );
}


// Modules (owner, 2026-12-08: "phele jo module k tabs ha usko card mein
// kardo. aur us k nechai jo permission arae ha woo hata do"): one tile
// per module, add-on or flag, in an accordion per part of the store's
// work (MSB, Retail, Money, Store — lib/storeModules.ts). A part with
// something switched on opens by itself; its header says how many are
// on.
//
// A switch sets a per-store override (PUT /feature-flags/{key}/
// stores/{id}); "Reset" clears it so the store follows its
// business-type bundle or the global default again. A module change
// reaches the store's users on their next shell load, and the Admin's
// boxes follow it at once (what a role on the Roles tab may hold).
const FEATURE_KIND_LABEL: Record<StoreFeatureRow["kind"], MessageKey> = {
  module: "saDrill.kindModule", addon: "saDrill.kindAddon", flag: "saDrill.kindFlag",
  email: "saDrill.kindEmail",
};

/** Which computer the store cashes checks on. A store moves it by
 *  itself once in 30 days; sooner is the platform's to allow. */
function CheckComputer({ storeId }: { storeId: number }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const computer = useStoreCheckComputer(storeId).data;
  const [busy, setBusy] = useState(false);
  if (!computer) return null;

  async function allow() {
    setBusy(true);
    try {
      await allowCheckComputerMove(storeId);
      toast({ message: t("saDrill.moveAllowed"), tone: "success" });
      await qc.invalidateQueries({ queryKey: ["superadmin", "store-check-computer", storeId] });
    } catch (e) {
      toastApiError(e, t("saDrill.moveAllowFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.teamMeta}>
      {computer.name
        ? t("saDrill.checkComputer", { name: computer.name })
        : t("saDrill.noCheckComputer")}
      {computer.next_move_at && (
        <>
          {" · "}
          {t("saDrill.nextMove", { when: formatDate(computer.next_move_at) })}
          {canDo("sa_stores.update") && (
            <>
              {" · "}
              <button
                type="button" className={styles.linkButton} disabled={busy}
                onClick={() => { void allow(); }}
              >
                {t("saDrill.allowMove")}
              </button>
            </>
          )}
        </>
      )}
    </div>
  );
}

function StoreModulesSection({ storeId }: { storeId: number }) {
  const features = useStoreFeatures(storeId);
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const [busyKey, setBusyKey] = useState<string | null>(null);

  function refresh() {
    // A module decides which boxes a role and the store's Admin may
    // hold (the Roles tab's cards), and the store's lists elsewhere
    // count it: every platform key (audit 2026-12-17 S8).
    void qc.invalidateQueries({ queryKey: ["superadmin"] });
  }

  async function setOverride(row: StoreFeatureRow, enabled: boolean) {
    setBusyKey(row.key);
    try {
      await setStoreOverride(row.key, storeId, enabled);
      refresh();
      toast({
        message: t(enabled ? "saDrill.featOn" : "saDrill.featOff", { label: row.label }),
        tone: "success",
      });
    } catch (e) {
      toastApiError(e, t("saDrill.featFailed"));
    } finally {
      setBusyKey(null);
    }
  }

  async function reset(row: StoreFeatureRow) {
    setBusyKey(row.key);
    try {
      await clearStoreOverride(row.key, storeId);
      refresh();
      toast({ message: t("saDrill.featReset", { label: row.label }), tone: "success" });
    } catch (e) {
      toastApiError(e, t("saDrill.featResetFailed"));
    } finally {
      setBusyKey(null);
    }
  }

  // "Turn a store's modules on or off" (sa_feature_flags.update).
  const canOverride = canDo("sa_feature_flags.update");
  const rows = features.data?.rows ?? [];
  if (features.isLoading) return <Loading />;
  if (features.isError) {
    return (
      <ErrorState
        message={t("saDrill.modulesFailed")}
        onRetry={() => { void features.refetch(); }}
      />
    );
  }
  if (rows.length === 0) return <EmptyState title={t("saDrill.noFlags")} />;
  return (
    <div className={styles.stack}>
      {STORE_MODULE_GROUPS.map((g) => {
        const mine = rows.filter((row) => storeModuleOf("features", row.key) === g.key);
        if (mine.length === 0) return null;
        const on = mine.filter((row) => row.effective).length;
        return (
          <Accordion
            key={g.key}
            title={t(g.title)}
            defaultOpen={on > 0}
            meta={(
              <Pill tone={on > 0 ? "accent" : "neutral"}>
                {t("saDrill.modulesOn", { on: fmtNumber(on), total: fmtNumber(mine.length) })}
              </Pill>
            )}
          >
            <div className={styles.moduleGrid}>
              {mine.map((row) => (
                <div key={row.key} className={styles.moduleTile}>
                  <div className={styles.moduleHead}>
                    <div className={styles.teamName}>{row.label}</div>
                    {canOverride && (
                      <Switch
                        checked={row.effective}
                        disabled={busyKey === row.key}
                        aria-label={t("saDrill.forStore", { label: row.label })}
                        onChange={(next) => { void setOverride(row, next); }}
                      />
                    )}
                  </div>
                  <div>
                    <Pill tone={row.effective ? "accent" : "neutral"}>
                      {row.effective ? t("saDrill.on") : t("saDrill.off")}
                    </Pill>
                    <span className={styles.featureKind}>
                      {Object.hasOwn(FEATURE_KIND_LABEL, row.kind) ? t(FEATURE_KIND_LABEL[row.kind]) : row.kind}
                    </span>
                  </div>
                  {row.description && (
                    <div className={styles.teamMeta}>{row.description}</div>
                  )}
                  <div className={styles.teamMeta}>
                    {row.override == null
                      ? t(row.default ? "saDrill.defaultOn" : "saDrill.defaultOff")
                      : t(row.default ? "saDrill.overriddenOn" : "saDrill.overriddenOff")}
                    {row.override != null && canOverride && (
                      <>
                        {" · "}
                        <button
                          type="button"
                          className={styles.linkButton}
                          disabled={busyKey === row.key}
                          onClick={() => { void reset(row); }}
                        >
                          {t("saDrill.resetDefault")}
                        </button>
                      </>
                    )}
                  </div>
                  {row.key === CHECK_DESK_FLAG && row.effective && (
                    <CheckComputer storeId={storeId} />
                  )}
                </div>
              ))}
            </div>
          </Accordion>
        );
      })}
    </div>
  );
}


// Roles (owner, 2026-12-08: "role jo banegay woo store ka jo page ha us
// mein banegay ... koi module enable karega toh team k ander jab role
// banayega toh us hisab se usko permission dikhegi waha woo role bana
// k user ko assign kar deta"): the store's saved roles, which hold only
// the boxes of the modules switched on (the store Admin's). One
// accordion per role: who holds it (its own logins and people from
// other stores) and what it opens, with Edit, Unassign and Delete.
// Every change goes through /superadmin/stores/{id}/roles (audited,
// sessions ended).

type TeamRow = DrillData["team"][number];

function StoreRolesTab({ storeId, team }: { storeId: number; team: TeamRow[] }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const roles = useStoreRoles(storeId);
  const members = useStoreMembers(canDo("sa_users.read") ? storeId : undefined);
  const canEdit = canDo("sa_store_permissions.update");
  const [editing, setEditing] = useState<StoreRole | "new" | null>(null);
  const [deleting, setDeleting] = useState<StoreRole | null>(null);
  const [unassigning, setUnassigning] = useState<StoreRole | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    // Roles, who holds them, the store's people and the Users list.
    void qc.invalidateQueries({ queryKey: ["superadmin"] });
  }

  async function doDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await deleteStoreRole(storeId, deleting.id);
      refresh();
      toast({ message: t("saDrill.roleDeleted", { name: deleting.name }), tone: "success" });
      setDeleting(null);
    } catch (e) {
      toastApiError(e, t("saDrill.deleteFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function doUnassign() {
    if (!unassigning) return;
    setBusy(true);
    try {
      await unassignStoreRole(storeId, unassigning.id);
      refresh();
      toast({ message: t("saDrill.unassigned", { name: unassigning.name }), tone: "success" });
      setUnassigning(null);
    } catch (e) {
      toastApiError(e, t("saDrill.unassignFailed"));
    } finally {
      setBusy(false);
    }
  }

  // Who holds a role, by name: the store's own logins, then people
  // who also work at another store (where else is not shown, owner
  // 2026-12-10).
  const holdersOf = (roleId: number): string[] => [
    ...team.filter((u) => u.store_role_id === roleId)
      .map((u) => u.full_name || u.username),
    ...(members.data?.rows ?? []).filter((m) => m.store_role_id === roleId)
      .map((m) => m.full_name || m.username),
  ];
  const roleList = roles.data?.roles ?? [];
  return (
    <div className={styles.tabBody}>
      <Section
        title={t("saDrill.rolesTitle")}
        tip={t("saDrill.rolesIntro")}
        actions={canEdit ? (
          <Button size="sm" onClick={() => setEditing("new")}>{t("saDrill.newRole")}</Button>
        ) : undefined}
      >
        <StoreAdminRoleCard storeId={storeId} onSaved={refresh} />
        {roles.isLoading && <Loading />}
        {roles.isError && (
          <ErrorState
            message={apiErrorMessage(roles.error, t("saDrill.rolesFailed"))}
            onRetry={() => { void roles.refetch(); }}
          />
        )}
        {roles.data && roleList.length === 0 && (
          <EmptyState title={t("saDrill.noRoles")} />
        )}
        <div className={styles.stack}>
          {roleList.map((r) => {
            const holders = holdersOf(r.id);
            return (
              <Accordion
                key={r.id}
                title={r.name}
                meta={(
                  <Pill tone={r.member_count > 0 ? "accent" : "neutral"}>
                    {tn("saDrill.roleHolders", r.member_count, fmtNumber)}
                  </Pill>
                )}
              >
                <div className={styles.roleBody}>
                  {canEdit && (
                    <div className={styles.roleActions}>
                      <Button size="sm" tone="secondary" onClick={() => setEditing(r)}>
                        {t("common.edit")}
                      </Button>
                      {r.member_count > 0 && (
                        <Button size="sm" tone="secondary" onClick={() => setUnassigning(r)}>
                          {t("saDrill.unassign")}
                        </Button>
                      )}
                      {/* A role somebody has is unassigned first
                          (owner, 2026-12-08). */}
                      <Button
                        size="sm" tone="secondary"
                        disabled={r.member_count > 0}
                        onClick={() => setDeleting(r)}
                      >
                        {t("common.delete")}
                      </Button>
                      {r.member_count > 0 && (
                        <span className={styles.teamMeta}>{t("saDrill.unassignFirst")}</span>
                      )}
                    </div>
                  )}
                  <div>
                    <div className={styles.subhead}>{t("saDrill.heldBy")}</div>
                    <div className={styles.teamMeta}>
                      {/* Names this page cannot read (people from other
                          stores without the Users right) leave a dash:
                          the count is on the header. */}
                      {holders.length > 0 ? holders.join(", ")
                        : r.member_count > 0 ? "—" : t("saDrill.nobodyHolds")}
                    </div>
                  </div>
                  <div>
                    <div className={styles.subhead}>{t("saDrill.opens")}</div>
                    {/* Less what the store's Admin does not hold: that
                        opens nothing. */}
                    <RoleBoxes
                      matrix={onlyAllowed(r.matrix, adminBoxes(roles.data?.admin_grants))}
                    />
                  </div>
                </div>
              </Accordion>
            );
          })}
        </div>
      </Section>

      {editing != null && roles.data && (
        <StoreRoleModal
          storeId={storeId}
          role={editing === "new" ? null : editing}
          resources={roles.data.resources}
          actions={roles.data.actions}
          adminGrants={roles.data.admin_grants}
          onClose={() => setEditing(null)}
          onSaved={() => { refresh(); setEditing(null); }}
        />
      )}
      <ConfirmDialog
        open={unassigning != null}
        title={t("saDrill.unassignTitle", { name: unassigning?.name ?? "" })}
        message={t("saDrill.unassignBody", {
          names: unassigning ? holdersOf(unassigning.id).join(", ")
            || tn("saDrill.roleHolders", unassigning.member_count, fmtNumber) : "",
        })}
        confirmLabel={t("saDrill.unassign")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void doUnassign(); }}
        onCancel={() => setUnassigning(null)}
      />
      <ConfirmDialog
        open={deleting != null}
        title={t("saDrill.deleteRoleTitle", { name: deleting?.name ?? "" })}
        message={t("saDrill.deleteRoleBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void doDelete(); }}
        onCancel={() => setDeleting(null)}
      />
    </div>
  );
}

/** The store's Admin role (owner, 2026-12-10: "admin ka bolo ya owner
 *  ka role bolo toh woo super admin edit kar sake"). Its boxes follow
 *  the store's modules; the platform turns any of them on or off for
 *  this store, and every Retail Delete starts off everywhere. No store
 *  login edits it. */
function StoreAdminRoleCard({ storeId, onSaved }: {
  storeId: number;
  onSaved: () => void;
}) {
  const t = useT();
  const role = useStoreAdminRole(storeId);
  const [editing, setEditing] = useState(false);
  const canEdit = canDo("sa_store_permissions.update");
  if (role.isLoading) return <Loading />;
  if (role.isError || !role.data) {
    return (
      <ErrorState
        message={apiErrorMessage(role.error, t("saDrill.adminRoleFailed"))}
        onRetry={() => { void role.refetch(); }}
      />
    );
  }
  const data = role.data;
  return (
    <>
      <Accordion
        title={roleLabel("admin")}
        meta={data.changed.length > 0 ? (
          <Pill tone="warning">
            {tn("saDrill.adminRoleChanged", data.changed.length, fmtNumber)}
          </Pill>
        ) : undefined}
      >
        <div className={styles.roleBody}>
          <p className={styles.permIntro}>
            {t("saDrill.adminRoleIntro")}
            <InfoTip text={t("saDrill.adminRoleTip")} />
          </p>
          {canEdit && (
            <div className={styles.roleActions}>
              <Button size="sm" tone="secondary" onClick={() => setEditing(true)}>
                {t("common.edit")}
              </Button>
            </div>
          )}
          <div>
            <div className={styles.subhead}>{t("saDrill.opens")}</div>
            <RoleBoxes matrix={matrixOf(data.held)} />
          </div>
        </div>
      </Accordion>
      {editing && (
        <StoreAdminRoleModal
          storeId={storeId}
          role={data}
          onClose={() => setEditing(false)}
          onSaved={() => { setEditing(false); onSaved(); }}
        />
      )}
    </>
  );
}

/** ``["res.act", ...]`` as a role grid. */
function matrixOf(grants: string[]): StoreRole["matrix"] {
  const out: StoreRole["matrix"] = {};
  for (const g of grants) {
    const [res, act] = g.split(".");
    out[res] = { ...(out[res] ?? {}), [act]: true };
  }
  return out;
}

function StoreAdminRoleModal({ storeId, role, onClose, onSaved }: {
  storeId: number;
  role: StoreAdminRole;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const qc = useQueryClient();
  const [matrix, setMatrix] = useState<StoreRole["matrix"]>(
    () => matrixOf(role.held),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const allowed = adminBoxes(role.open);
  const actions = ["read", "create", "update", "delete"];
  const shown = areasWithBoxes(role.resources, actions, allowed);
  const title = t("saDrill.adminRoleEdit");

  async function save() {
    setBusy(true);
    setError(null);
    const grants = Object.entries(matrix).flatMap(([res, row]) => (
      Object.entries(row).filter(([act, on]) => on && allowed?.(res, act))
        .map(([act]) => `${res}.${act}`)
    ));
    try {
      const saved = await saveStoreAdminRole(storeId, grants);
      qc.setQueryData(storeAdminRoleKey(storeId), saved);
      toast({ message: t("saDrill.adminRoleSaved"), tone: "success" });
      onSaved();
    } catch (e) {
      setError(apiErrorMessage(e, t("saDrill.adminRoleSaveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={title} size="lg">
      <div className={styles.roleForm}>
        {error && <Alert tone="error">{error}</Alert>}
        <p className={styles.permIntro}>
          {t("saDrill.adminRoleNote")}
          <InfoTip text={t("saDrill.adminRoleNoteTip")} />
        </p>
        <PermissionMatrixTable
          resources={shown}
          actions={actions}
          available={allowed}
          checked={(r, a) => matrix[r]?.[a] ?? false}
          onToggle={(r, a) => setMatrix((m) => ({ ...m, [r]: toggleMatrixCell(m[r], a, r) }))}
          disabled={busy}
          resourceHeader={t("userForm.area")}
          ariaContext={roleLabel("admin")}
          grouped
        />
      </div>
      <ModalActions>
        <Button tone="secondary" type="button" disabled={busy} onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="button" busy={busy} disabled={busy} onClick={() => { void save(); }}>
          {busy ? t("common.saving") : t("common.saveChanges")}
        </Button>
      </ModalActions>
    </Modal>
  );
}

// View, Add, Edit, Delete: the grid's column order.
const ACTION_ORDER = ["read", "create", "update", "delete"];
function actionRank(action: string): number {
  const i = ACTION_ORDER.indexOf(action);
  return i < 0 ? ACTION_ORDER.length : i;
}

/** What a role opens, read-only: each area it touches, by name,
 *  with the actions it gives there in the grid's column order. */
function RoleBoxes({ matrix }: { matrix: StoreRole["matrix"] }) {
  const t = useT();
  const areas = Object.entries(matrix)
    .map(([res, row]) => ({
      res,
      acts: Object.entries(row).filter(([, on]) => on).map(([a]) => a)
        .sort((a, b) => actionRank(a) - actionRank(b)),
    }))
    .filter((a) => a.acts.length > 0)
    .sort((a, b) => resourceLabel(a.res).localeCompare(resourceLabel(b.res)));
  if (areas.length === 0) {
    return <div className={styles.teamMeta}>{t("saDrill.opensNothing")}</div>;
  }
  return (
    <ul className={styles.boxList}>
      {areas.map((a) => (
        <li key={a.res} className={styles.boxRow}>
          <span className={styles.boxArea}>{resourceLabel(a.res)}</span>
          <span className={styles.boxActs}>
            {a.acts.map((act) => <Pill key={act} tone="neutral">{actionLabel(act)}</Pill>)}
          </span>
        </li>
      ))}
    </ul>
  );
}


// Users: the store's own logins. An own login who is not the Admin is
// given one of the store's roles here. People from other stores (one
// login, more than one store, owner 2026-12-04) are not listed: their
// card was removed (owner, 2026-12-10, "hata do card aur uska code"),
// the store changes them on its own Employees page, and the Overview's
// People and the role holders still count them. The superadmin never
// ADDS anyone directly: people are invited (owner, 2026-12-09).

/** An own login the picker can move: the store's Admin or one of its
 *  Employees (a leftover accountant login keeps its pill). */
function pickable(u: TeamRow): boolean {
  return u.role === "admin" || u.role === "employee";
}

/** The picker's value for an own login. */
function pickOf(u: TeamRow): string {
  if (u.role === "admin") return "admin";
  return u.store_role_id != null ? `saved:${u.store_role_id}` : "";
}

function StoreUsersTab({ storeId, team, signInBusy, onSignInAs }: {
  storeId: number;
  team: TeamRow[];
  signInBusy: boolean;
  onSignInAs: (userId: number) => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const canRead = canDo("sa_store_permissions.read");
  const canEdit = canDo("sa_store_permissions.update");
  const roles = useStoreRoles(canRead ? storeId : undefined);
  const [removingUser, setRemovingUser] = useState<TeamRow | null>(null);
  const [busyUser, setBusyUser] = useState<number | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  // Deleting a person (owner, 2026-12-08): "Users" right on the page.
  const canDeleteUser = canDo("sa_users.update");
  const roleList = roles.data?.roles ?? [];
  // Inviting someone (owner, 2026-12-09): email + the store's Admin or
  // one of its roles; they accept, nobody types a password. Making
  // someone the Admin is the store-roles right, like the role picker
  // (audit 2026-12-17 S2); a saved role needs the roles list.
  const canInviteAdmin = canEdit;
  const canInvite = canInviteAdmin || roleList.length > 0;
  const [inviting, setInviting] = useState(false);

  function refresh() {
    // The store's people, its roles' holders, the Users list.
    void qc.invalidateQueries({ queryKey: ["superadmin"] });
  }

  // The picker's value: "admin", `saved:<id>`, or "" (no saved role).
  async function giveRole(user: TeamRow, value: string) {
    const body = value === "admin"
      ? { role: "admin" as const }
      : value.startsWith("saved:")
        ? { role: "employee" as const, role_id: Number(value.slice("saved:".length)) }
        : { role_id: null };
    setBusyUser(user.id);
    try {
      const res = await assignStoreRole(storeId, user.id, body);
      refresh();
      const name = user.full_name || user.username;
      toast({
        message: value === "admin"
          ? t("saDrill.madeAdmin", { name })
          : res.store_role_name
            ? t("saDrill.roleGiven", { name, role: res.store_role_name })
            : t("saDrill.roleTaken", { name }),
        tone: "success",
      });
    } catch (e) {
      toastApiError(e, t("saDrill.assignFailed"));
    } finally {
      setBusyUser(null);
    }
  }

  async function doDeleteUser() {
    if (!removingUser) return;
    setDeleteBusy(true);
    const name = removingUser.full_name || removingUser.username;
    try {
      await deleteStoreUser(storeId, removingUser.id);
      refresh();
      toast({ message: t("saDrill.userDeleted", { name }), tone: "success" });
      setRemovingUser(null);
    } catch (e) {
      toastApiError(e, t("saDrill.deleteUserFailed"));
    } finally {
      setDeleteBusy(false);
    }
  }

  const columns: DataColumn<TeamRow>[] = [
    {
      key: "name", header: t("common.name"),
      render: (u) => (
        <div className={styles.personCell}>
          <div className={styles.teamName}>{u.full_name || u.username}</div>
          <div className={styles.teamMeta}>
            {[
              signInNames(u, u.full_name || u.username),
              !u.email && !looksLikeEmail(u.username) && t("saDrill.noEmail"),
            ].filter(Boolean).join(" · ")}
          </div>
        </div>
      ),
    },
    {
      key: "role", header: t("employee.role"),
      render: (u) => (
        <div className={styles.roleCell}>
          {/* ONE picker (owner, 2026-12-09): the store's Admin or one
              of its roles, so the platform makes someone Admin or
              takes Admin away ("ek admin hona zaruri ha": the server
              refuses the last one). */}
          {!(canRead && canEdit && pickable(u)) && <RolePill role={u.role} />}
          {canRead && canEdit && pickable(u) ? (
            <Select
              className={styles.roleSelect}
              aria-label={t("saDrill.roleFor", { name: u.full_name || u.username })}
              value={pickOf(u)}
              disabled={busyUser === u.id || roles.isLoading || roles.isError}
              onChange={(e) => { void giveRole(u, e.target.value); }}
            >
              {u.role === "employee" && <option value="">{t("saDrill.noRole")}</option>}
              <option value="admin">{roleLabel("admin")}</option>
              {roleList.length > 0 && (
                <optgroup label={t("userForm.yourRoles")}>
                  {roleList.map((r) => (
                    <option key={r.id} value={`saved:${r.id}`}>{r.name}</option>
                  ))}
                </optgroup>
              )}
            </Select>
          ) : (
            u.store_role_name && <Pill tone="neutral">{u.store_role_name}</Pill>
          )}
          {/* A role the store once gave its Admin shows; Remove role
              takes it off. */}
          {canRead && canEdit && u.role === "admin" && u.store_role_name && (
            <Pill tone="neutral">{u.store_role_name}</Pill>
          )}
        </div>
      ),
    },
    {
      key: "status", header: t("common.status"),
      render: (u) => (
        <Pill tone={u.is_active ? "accent" : "neutral"}>
          {u.is_active ? t("common.active") : t("common.inactive")}
        </Pill>
      ),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (u) => (
        <RowActions
          title={u.full_name || u.username}
          actions={[
            {
              label: t("saDrill.signInAs"),
              hidden: !u.is_active,
              busy: signInBusy, disabled: signInBusy,
              perm: "sa_impersonate.update",
              onClick: () => onSignInAs(u.id),
            },
            {
              label: t("saDrill.removeRole"),
              hidden: !(canEdit && u.role !== "employee" && u.store_role_name),
              busy: busyUser === u.id, disabled: busyUser === u.id,
              onClick: () => { void giveRole(u, ""); },
            },
            {
              label: t("common.delete"),
              tone: "danger",
              hidden: !canDeleteUser,
              disabled: busyUser === u.id,
              onClick: () => setRemovingUser(u),
            },
          ]}
        />
      ),
    },
  ];

  return (
    <div className={styles.stack}>
      {canInvite && (
        <div className={styles.tabToolbar}>
          <Button size="sm" perm="sa_users.update" onClick={() => setInviting(true)}>
            {t("invite.button")}
          </Button>
        </div>
      )}
      <Accordion
        defaultOpen
        title={t("saDrill.ownLogins", { count: fmtNumber(team.length) })}
        subtitle={canRead ? t("saDrill.onlyEmployees") : undefined}
      >
        <DataTable
          columns={columns}
          rows={team}
          rowKey={(u) => u.id}
          emptyTitle={t("saDrill.noTeam")}
        />
      </Accordion>

      {canDo("sa_users.read") && <StoreInvitesSection storeId={storeId} />}
      {inviting && (
        <InviteModal
          onClose={() => setInviting(false)}
          target={{
            roles: roleList,
            canGiveAdmin: canInviteAdmin,
            send: (body) => sendStoreInvite(storeId, body),
            queryKey: storeInvitesKey(storeId),
          }}
        />
      )}

      <ConfirmDialog
        open={removingUser != null}
        title={t("saDrill.deleteUserTitle", {
          name: removingUser ? removingUser.full_name || removingUser.username : "",
        })}
        message={t("saDrill.deleteUserBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={deleteBusy}
        onConfirm={() => { void doDeleteUser(); }}
        onCancel={() => setRemovingUser(null)}
      />
    </div>
  );
}


/** Make or change one of the store's roles: a name and the boxes,
 *  only those of the modules switched on (the store Admin's). An
 *  edited role keeps a box it already had for a module now off. */
function StoreRoleModal({
  storeId, role, resources, actions, adminGrants, onClose, onSaved,
}: {
  storeId: number;
  role: StoreRole | null;
  resources: string[];
  actions: string[];
  adminGrants: string[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [name, setName] = useState(role?.name ?? "");
  const [matrix, setMatrix] = useState<StoreRole["matrix"]>(
    () => structuredClone(role?.matrix ?? {}),
  );
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const allowed = adminBoxes(adminGrants);
  // A changed grid is re-applied to everyone who holds the role and
  // signs them out; a rename alone touches nobody.
  const gridChanged = role != null
    && JSON.stringify(matrix) !== JSON.stringify(role.matrix);
  const shown = areasWithBoxes(resources, actions, allowed);
  const title = role ? t("saDrill.editRole") : t("saDrill.newRole");

  function trySave() {
    setTried(true);
    if (!name.trim()) return;
    if (role && gridChanged && role.member_count > 0) {
      setConfirming(true);
      return;
    }
    void save();
  }

  async function save() {
    setConfirming(false);
    setBusy(true);
    setError(null);
    try {
      if (role) {
        const res = await updateStoreRole(
          storeId, role.id,
          gridChanged ? { name: name.trim(), matrix } : { name: name.trim() },
        );
        const n = res.affected_members?.length ?? 0;
        toast({
          message: n
            ? tn("saDrill.roleSavedFor", n, fmtNumber)
            : t("saDrill.roleSaved", { name: res.name }),
          tone: "success",
        });
      } else {
        const res = await createStoreRole(storeId, {
          name: name.trim(), matrix: onlyAllowed(matrix, allowed),
        });
        toast({ message: t("saDrill.roleCreated", { name: res.name }), tone: "success" });
      }
      onSaved();
    } catch (e) {
      setError(apiErrorMessage(e, t("saDrill.roleFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={title} size="lg">
      <div className={styles.roleForm}>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label={t("saDrill.roleName")}
          required
          error={tried && !name.trim() ? t("saDrill.roleNameNeeded") : undefined}
        >
          <Input
            value={name}
            maxLength={60}
            disabled={busy}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <p className={styles.permIntro}>{t("saDrill.roleBoxesNote")}</p>
        <PermissionMatrixTable
          resources={shown}
          actions={actions}
          available={allowed}
          checked={(r, a) => matrix[r]?.[a] ?? false}
          onToggle={(r, a) => setMatrix((m) => ({ ...m, [r]: toggleMatrixCell(m[r], a, r) }))}
          disabled={busy}
          resourceHeader={t("userForm.area")}
          ariaContext={name || title}
          grouped
        />
      </div>
      <ModalActions>
        <Button tone="secondary" type="button" disabled={busy} onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="button" busy={busy} disabled={busy} onClick={trySave}>
          {role ? t("saDrill.saveRole") : t("saDrill.createRole")}
        </Button>
      </ModalActions>
      <ConfirmDialog
        open={confirming}
        title={t("saDrill.reapplyTitle")}
        message={tn("saDrill.reapplyBody", role?.member_count ?? 0, fmtNumber)}
        confirmLabel={t("saDrill.saveRole")}
        busy={busy}
        onConfirm={() => { void save(); }}
        onCancel={() => setConfirming(false)}
      />
    </Modal>
  );
}


/** The store's open invites, from the store or the platform, with
 *  Invite again and Cancel. Shown only while there is one. */
function StoreInvitesSection({ storeId }: { storeId: number }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const invites = useSuperadminStoreInvites(storeId);
  const [busy, setBusy] = useState(false);
  const [cancelRow, setCancelRow] = useState<StoreInviteRow | null>(null);

  async function run(job: () => Promise<unknown>, done: string, failed: string) {
    setBusy(true);
    try {
      await job();
      toast({ message: done, tone: "success" });
      void qc.invalidateQueries({ queryKey: storeInvitesKey(storeId) });
    } catch (err) {
      toastApiError(err, failed);
    } finally {
      setBusy(false);
    }
  }

  const rows = invites.data?.rows ?? [];
  if (rows.length === 0) return null;
  return (
    <Accordion
      defaultOpen
      title={t("saDrill.invitesN", { count: fmtNumber(rows.length) })}
      subtitle={t("saDrill.invitesHint")}
    >
      <InviteTable
        rows={rows}
        busy={busy}
        perm="sa_users.update"
        onAgain={(r) => {
          void run(
            () => sendStoreInvite(storeId, againBody(r)),
            t("invite.sent", { email: r.email }),
            t("invite.sendFailed"),
          );
        }}
        onCancel={setCancelRow}
      />
      <ConfirmDialog
        open={cancelRow != null}
        title={t("invite.cancelTitle")}
        message={t("invite.cancelBody", { email: cancelRow?.email ?? "" })}
        confirmLabel={t("invite.cancel")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => {
          const row = cancelRow;
          setCancelRow(null);
          if (row) {
            void run(
              () => cancelStoreInvite(storeId, row.id),
              t("invite.cancelled"), t("invite.cancelFailed"),
            );
          }
        }}
        onCancel={() => setCancelRow(null)}
      />
    </Accordion>
  );
}

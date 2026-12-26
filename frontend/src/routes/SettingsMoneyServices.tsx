import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useSessionStatus, type MTCompanyEntry } from "../api/account";
import {
  ALL_SERVICES_ON, COMPANY_SERVICE_KEYS, MONEY_SERVICES_KEY,
  updateMoneyServices, useMoneyServices,
  type CompanyServices, type MoneyServicesSettings, type MoneyServicesUpdate,
} from "../api/moneyServices";
import { TRANSFER_CHOICES_KEY } from "../api/transfers";
import {
  achStreamLabel, scheduleSummary, useAchSetup, type AchSchedule,
} from "../api/batches";
import { AchScheduleModal } from "../components/AchAutoReconcile";
import { GetCheckDesk } from "../components/GetCheckDesk";
import { CHECK_DESK_FLAG } from "../components/navConfig";
import {
  Alert, AppLink, Button, Card, ConfirmDialog, DataTable, DateInput, EmptyState, ErrorState,
  Field, FormActions, InfoTip, Input, Loading, Modal, ModalActions,
  MoneyInput, Pill, RowActions, Section, SectionTitle, Select, Switch, useToast,
  type DataColumn,
} from "../components/ui";
import { canAccess, canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { formatDate, todayIso } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { MONEY_SERVICES_MODULE, RETURNED_CHECKS_MODULE } from "../lib/storeModules";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import { useT, type MessageKey } from "../i18n";
import styles from "./SettingsMoneyServices.module.css";

// Store settings → Money services (/settings/money-services): every
// MSB setting in one spot (owner, 2026-12-14). The cards:
//   • Companies — one row per company; the row opens the company
//     popup (on / off, what it handles, its money order charge, its
//     agent number and, with ACH auto-reconcile on, its ACH schedule,
//     which opens the ACH batches page's own popup), Add
//     opens the same popup empty (UI-STANDARDS §2), Remove asks first.
//     The popup saves the roster at once.
//   • Transfers, Bank for money services and Returned checks — the
//     federal remittance tax rate, the transfer form's countries, the
//     transfer receipt (where the platform switched it on), the bank
//     the money services run through (how many accounts to connect,
//     which fee rules apply, which account is the MSB one) and the
//     default returned check fee. One form, one Save, the unsaved
//     changes guard.
//   • Also set up elsewhere — links to MSB setup that lives on its
//     own page, each shown only to someone who may open it.
// Its own box, `money_services` (View / Edit). Only where the store
// has Money services (`module_money_services`).

/** The five things a company can handle, in the order the popup and
 *  the list show them. Money orders read the `money_orders` switch. */
type ServiceKey = (typeof COMPANY_SERVICE_KEYS)[number] | "money_order";

const SERVICE_LABEL: Record<ServiceKey, MessageKey> = {
  transfer: "money.svcTransfer",
  // The daily book's own tab names, so the two always match.
  bill_payment: "daily.billPayments",
  top_up: "daily.topUps",
  recharge: "daily.recharges",
  money_order: "daily.moneyOrders",
};

function servicesOf(c: MTCompanyEntry): CompanyServices {
  return { ...ALL_SERVICES_ON, ...(c.services ?? {}) };
}

function handles(c: MTCompanyEntry, key: ServiceKey): boolean {
  return key === "money_order" ? c.money_orders !== false : servicesOf(c)[key];
}

export default function SettingsMoneyServices() {
  const t = useT();
  const identity = getCurrentIdentity();
  const status = useSessionStatus();
  const moduleOn = status.data?.features?.includes(MONEY_SERVICES_MODULE) ?? false;
  const { data, isLoading, isError, error, refetch, isFetching } = useMoneyServices();

  if (identity?.store_id == null) {
    return (
      <Card>
        <SectionTitle>{t("settings.tabMoneyServices")}</SectionTitle>
        <p className={styles.muted}>{t("money.signIn")}</p>
      </Card>
    );
  }
  if (status.isLoading) {
    return <Card><SectionTitle>{t("settings.tabMoneyServices")}</SectionTitle><Loading /></Card>;
  }
  if (!moduleOn) {
    return (
      <Card>
        <EmptyState title={t("money.offTitle")} body={t("money.offBody")} />
      </Card>
    );
  }
  if (isLoading) {
    return <Card><SectionTitle>{t("settings.tabMoneyServices")}</SectionTitle><Loading /></Card>;
  }
  if (isError || !data) {
    return (
      <Card>
        <SectionTitle>{t("settings.tabMoneyServices")}</SectionTitle>
        <ErrorState
          message={apiErrorMessage(error, t("money.loadFailed"))}
          onRetry={() => { void refetch(); }}
          busy={isFetching}
        />
      </Card>
    );
  }
  return (
    <div className={styles.page}>
      <CompaniesCard settings={data.settings} />
      <TransfersCard settings={data.settings} />
      <CheckDeskCard />
      <ElsewhereCard />
    </div>
  );
}

/** Everything a Money services save changes, refreshed in one go. */
function useAfterSave() {
  const queryClient = useQueryClient();
  return async (next: MoneyServicesSettings) => {
    queryClient.setQueryData(
      [...MONEY_SERVICES_KEY, getCurrentIdentity()?.store_id],
      { settings: next },
    );
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["admin", "store-info"] }),
      // The transfer + batch forms and the daily book pick from these.
      queryClient.invalidateQueries({ queryKey: TRANSFER_CHOICES_KEY }),
      queryClient.invalidateQueries({ queryKey: ["dailybook"] }),
      // Money order charges change the Monthly P&L.
      queryClient.invalidateQueries({ queryKey: ["monthly"] }),
      // Each company has its "MT ACH" bank tag and its ACH schedule.
      queryClient.invalidateQueries({ queryKey: ["bank", "categories"] }),
      queryClient.invalidateQueries({ queryKey: ["batches"] }),
    ]);
  };
}

// ── Companies ───────────────────────────────────────────────

function CompaniesCard({ settings }: { settings: MoneyServicesSettings }) {
  const t = useT();
  const toast = useToast();
  const afterSave = useAfterSave();
  const canEdit = canDo("money_services.update");
  const companies = settings.mt_companies;
  // null = closed; "new" = Add; a name = that company.
  const [open, setOpen] = useState<string | null>(null);
  const [removing, setRemoving] = useState<MTCompanyEntry | null>(null);
  const [busy, setBusy] = useState(false);
  const [removeErr, setRemoveErr] = useState<string | null>(null);
  // The company's ACH schedule (ACH auto-reconcile, opt-in per store):
  // shown in its popup to someone who may see batches; editing it
  // opens the ACH batches page's own schedule popup in its place.
  const ach = useAchSetup(canDo("batches.read"));
  const achSetup = ach.data?.enabled ? ach.data : null;
  const [achOpen, setAchOpen] = useState<
    { company: string; schedule: AchSchedule | null } | null
  >(null);

  async function onRemove() {
    if (!removing) return;
    setBusy(true);
    setRemoveErr(null);
    try {
      const res = await updateMoneyServices({
        mt_companies: companies.filter((c) => c.name !== removing.name),
      });
      await afterSave(res.settings);
      toast({ message: t("money.removed", { name: removing.name }), tone: "success" });
      setRemoving(null);
    } catch (e) {
      setRemoveErr(apiErrorMessage(e, t("money.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const columns: DataColumn<MTCompanyEntry>[] = [
    {
      key: "name", header: t("money.colCompany"),
      render: (c) => <strong>{c.name}</strong>,
    },
    {
      key: "handles", header: t("money.colHandles"),
      render: (c) => {
        const on = (Object.keys(SERVICE_LABEL) as ServiceKey[]).filter((k) => handles(c, k));
        return on.length === 0 ? (
          <span className={styles.muted}>{t("money.handlesNothing")}</span>
        ) : (
          <span className={styles.pills}>
            {on.map((k) => <Pill key={k} tone="neutral">{t(SERVICE_LABEL[k])}</Pill>)}
          </span>
        );
      },
    },
    {
      key: "charge", header: t("money.colCharge"), align: "right",
      render: (c) => (handles(c, "money_order") && (c.money_order_charge ?? 0) > 0
        ? fmtMoney2(c.money_order_charge ?? 0) : "—"),
    },
    {
      key: "status", header: t("money.colStatus"),
      render: (c) => (c.enabled
        ? <Pill tone="success">{t("money.shown")}</Pill>
        : <Pill tone="neutral">{t("money.hidden")}</Pill>),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (c) => (canEdit && companies.length > 1 ? (
        <RowActions
          title={c.name}
          actions={[{
            label: t("money.remove"),
            perm: "money_services.update",
            tone: "danger",
            onClick: () => { setRemoveErr(null); setRemoving(c); },
          }]}
        />
      ) : null),
    },
  ];

  return (
    <Card>
      <Section
        title={<>{t("money.companies")}<InfoTip text={t("money.companiesTip")} /></>}
        actions={canEdit ? (
          <Button tone="secondary" size="sm" onClick={() => setOpen("new")}>
            {t("money.addCompanyButton")}
          </Button>
        ) : undefined}
      >
        <DataTable
          columns={columns}
          rows={companies}
          rowKey={(c) => c.name}
          // The row opens the company (UI-STANDARDS §7 "Opening a row");
          // read-only for someone who may only view.
          onRowClick={(c) => setOpen(c.name)}
          rowLabel={(c) => t("common.openNamed", { name: c.name })}
          emptyTitle={t("money.noCompanies")}
        />
      </Section>

      {open != null && (
        <CompanyModal
          companies={companies}
          name={open === "new" ? null : open}
          canEdit={canEdit}
          achSchedules={achSetup && open !== "new"
            ? achSetup.schedules.filter((x) => x.company.toLowerCase() === open.toLowerCase())
            : null}
          onOpenAch={(schedule) => { setAchOpen({ company: open, schedule }); setOpen(null); }}
          onClose={() => setOpen(null)}
          onSaved={async (next, name, added) => {
            await afterSave(next);
            setOpen(null);
            toast({
              message: added ? t("money.added", { name }) : t("money.companySaved", { name }),
              tone: "success",
            });
          }}
        />
      )}

      {achOpen && achSetup && (
        <AchScheduleModal
          setup={achSetup}
          schedule={achOpen.schedule}
          company={achOpen.company}
          onClose={() => setAchOpen(null)}
        />
      )}

      <ConfirmDialog
        open={removing != null}
        title={t("money.removeTitle", { name: removing?.name ?? "" })}
        message={t("money.removeMessage")}
        confirmLabel={t("money.remove")}
        confirmTone="danger"
        busy={busy}
        error={removeErr}
        onConfirm={() => { void onRemove(); }}
        onCancel={() => setRemoving(null)}
      />
    </Card>
  );
}

/** Add or edit one company: a popup (UI-STANDARDS §2). Saves the
 *  whole roster with this company changed or added, so the server's
 *  one writer checks the list as a whole (names, duplicates, caps). */
function CompanyModal({
  companies, name, canEdit, achSchedules, onOpenAch, onClose, onSaved,
}: {
  companies: MTCompanyEntry[];
  /** null = Add. */
  name: string | null;
  canEdit: boolean;
  /** The company's ACH schedules; null hides the section (ACH
   *  auto-reconcile off, no batches access, or a company being added). */
  achSchedules: AchSchedule[] | null;
  /** Open the ACH schedule popup (null = a new one) in this one's place. */
  onOpenAch: (schedule: AchSchedule | null) => void;
  onClose: () => void;
  onSaved: (next: MoneyServicesSettings, name: string, added: boolean) => Promise<void>;
}) {
  const t = useT();
  const existing = name == null ? null : companies.find((c) => c.name === name) ?? null;
  const [draft, setDraft] = useState<MTCompanyEntry>(() => existing
    ? { ...existing, services: servicesOf(existing) }
    : {
      name: "", enabled: true, money_orders: true, money_order_charge: 0,
      services: { ...ALL_SERVICES_ON }, agent_number: "",
    });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const adding = existing == null;
  const readOnly = !canEdit;

  function setService(key: ServiceKey, on: boolean) {
    setDraft((d) => (key === "money_order"
      ? { ...d, money_orders: on }
      : { ...d, services: { ...servicesOf(d), [key]: on } }));
  }

  function nameError(): string | null {
    const trimmed = draft.name.trim();
    if (!trimmed) return t("money.nameRequired");
    if (trimmed.includes(",")) return t("money.companyComma");
    if (companies.some((c) => c.name.toLowerCase() === trimmed.toLowerCase())) {
      return t("money.alreadyListed", { name: trimmed });
    }
    return null;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (readOnly) return;
    setErr(null);
    const entry: MTCompanyEntry = {
      ...draft,
      name: draft.name.trim(),
      // A charge only means something while the company sells money
      // orders; off keeps the saved charge (null) rather than 0.
      money_order_charge: draft.money_orders ? draft.money_order_charge ?? 0 : null,
    };
    if (adding) {
      const problem = nameError();
      if (problem) { setErr(problem); return; }
    }
    const roster = adding
      ? [...companies, entry]
      : companies.map((c) => (c.name === entry.name ? entry : c));
    setBusy(true);
    try {
      const res = await updateMoneyServices({ mt_companies: roster });
      await onSaved(res.settings, entry.name, adding);
    } catch (e2) {
      setErr(apiErrorMessage(e2, t("money.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      disabled={busy}
      title={adding ? t("money.addCompanyTitle") : draft.name}
    >
      <form className="ds-form" onSubmit={(e) => { void onSubmit(e); }}>
        {adding && (
          <Field label={t("money.companyName")} hint={t("money.companyNameHint")}>
            <Input
              type="text"
              value={draft.name}
              maxLength={30}
              placeholder={t("money.addCompany")}
              onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))}
            />
          </Field>
        )}
        <Field label={t("money.agentNumber")} hint={t("money.agentNumberHint")}>
          <Input
            type="text"
            value={draft.agent_number ?? ""}
            maxLength={30}
            disabled={readOnly}
            onChange={(e) => setDraft((d) => ({ ...d, agent_number: e.target.value }))}
          />
        </Field>
        <Switch
          checked={draft.enabled}
          disabled={readOnly}
          onChange={(next) => setDraft((d) => ({ ...d, enabled: next }))}
        >
          {t("money.showCompany")}
        </Switch>
        <p className={styles.hint}>{t("money.showCompanyHint")}</p>

        <Section title={<>{t("money.handlesTitle")}<InfoTip text={t("money.handlesTip")} /></>}>
          <div className={styles.switches}>
            {(Object.keys(SERVICE_LABEL) as ServiceKey[]).map((k) => (
              <Switch
                key={k}
                checked={handles(draft, k)}
                disabled={readOnly || !draft.enabled}
                onChange={(on) => setService(k, on)}
              >
                {t(SERVICE_LABEL[k])}
              </Switch>
            ))}
          </div>
          {/* The charge only means something for a company that sells
              money orders, so it is not shown otherwise. */}
          {draft.money_orders && (
            <Field
              label={<>{t("money.chargeLabel")}<InfoTip text={t("money.chargeTip")} /></>}
            >
              <MoneyInput
                value={draft.money_order_charge ?? 0}
                onChange={(v) => setDraft((d) => ({ ...d, money_order_charge: v }))}
                disabled={readOnly}
                placeholder="0.00"
                aria-label={t("money.chargeAria", { name: draft.name || t("money.companyName") })}
              />
            </Field>
          )}
        </Section>

        {achSchedules && (
          <Section
            title={<>{t("money.achTitle")}<InfoTip text={t("money.achTip")} /></>}
            actions={achSchedules.length < 2 ? (
              <Button tone="secondary" size="sm" perm="batches.update"
                disabled={busy} onClick={() => onOpenAch(null)}>
                {t("money.achAdd")}
              </Button>
            ) : undefined}
          >
            {achSchedules.length === 0 ? (
              <p className={styles.hint}>{t("money.achNone")}</p>
            ) : (
              <ul className={styles.achList}>
                {achSchedules.map((x) => (
                  <li key={x.id}>
                    <span>
                      <strong>{achStreamLabel(x.stream)}</strong>{" "}
                      <span className={styles.muted}>{scheduleSummary(x.pull_days)}</span>
                    </span>
                    {!x.active && <Pill tone="neutral">{t("ach.off")}</Pill>}
                    <Button tone="ghost" size="sm" perm="batches.update"
                      disabled={busy} onClick={() => onOpenAch(x)}>
                      {t("ach.edit")}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        )}

        {err && <Alert tone="error">{err}</Alert>}

        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>
            {readOnly ? t("common.close") : t("common.cancel")}
          </Button>
          {!readOnly && (
            <Button type="submit" busy={busy} disabled={busy}>
              {busy ? t("common.saving") : adding ? t("money.addCompanyButton") : t("common.save")}
            </Button>
          )}
        </ModalActions>
      </form>
    </Modal>
  );
}

// ── Transfers ───────────────────────────────────────────────

interface TransfersDraft {
  taxPct: string;
  countries: string[];
  logo: string;
  footer: string;
  taxId: string;
  bank: string;
  msbAccountId: number;
  rcFee: number;
  achSmall: number;
}

function draftOf(s: MoneyServicesSettings): TransfersDraft {
  return {
    // Stored as a decimal (0.01 = 1%); people think in percents.
    taxPct: ((s.federal_tax_rate || 0) * 100).toFixed(2),
    countries: [...s.transfer_countries],
    logo: s.receipt_logo_url,
    footer: s.receipt_footer,
    taxId: s.receipt_tax_id,
    bank: s.msb_bank ?? "",
    msbAccountId: s.msb_bank_account_id ?? 0,
    rcFee: s.return_check_fee_default,
    achSmall: s.ach_small_difference,
  };
}

function TransfersCard({ settings }: { settings: MoneyServicesSettings }) {
  const t = useT();
  const toast = useToast();
  const afterSave = useAfterSave();
  const canEdit = canDo("money_services.update");
  // The default returned check fee belongs to returned checks: a store
  // without that module never sees it, and its save leaves it alone.
  const returnedOn = useSessionStatus().data?.features
    ?.includes(RETURNED_CHECKS_MODULE) ?? false;
  const [draft, setDraft] = useState<TransfersDraft>(() => draftOf(settings));
  const [baseline, setBaseline] = useState(() => JSON.stringify(draftOf(settings)));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // A save elsewhere on the page (the company popup) refreshes the
  // settings: take the server's values only while nothing is typed
  // (React's "adjust state when a prop changes" pattern).
  const [seen, setSeen] = useState(settings);
  if (seen !== settings) {
    setSeen(settings);
    if (JSON.stringify(draft) === baseline) {
      setDraft(draftOf(settings));
      setBaseline(JSON.stringify(draftOf(settings)));
    }
  }

  const isDirty = JSON.stringify(draft) !== baseline;
  const guard = useUnsavedGuard(isDirty && !busy && canEdit, {
    message: t("money.unsavedMessage"),
  });
  const taxPct = Number(draft.taxPct);
  const taxInvalid = draft.taxPct.trim() === "" || !Number.isFinite(taxPct)
    || taxPct < 0 || taxPct > 100;

  // A new bank (owner, Q25-Q27) is confirmed in a popup that also
  // asks the first day its rules apply to; rows before keep theirs.
  const bankChanged = draft.bank !== (settings.msb_bank ?? "");
  const [bankConfirm, setBankConfirm] = useState(false);
  const [since, setSince] = useState(() => todayIso());

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (taxInvalid) { setErr(t("money.taxInvalid")); return; }
    if (bankChanged) { setSince(todayIso()); setBankConfirm(true); return; }
    void save();
  }

  async function save() {
    setErr(null);
    setBusy(true);
    const body: MoneyServicesUpdate = {
      federal_tax_rate: taxPct / 100,
      transfer_countries: draft.countries,
    };
    if (settings.receipt_enabled) {
      body.receipt_logo_url = draft.logo;
      body.receipt_footer = draft.footer;
      body.receipt_tax_id = draft.taxId;
    }
    body.msb_bank = draft.bank;
    if (bankChanged && since) body.msb_bank_since = since;
    body.ach_small_difference = draft.achSmall;
    if (returnedOn) body.return_check_fee_default = draft.rcFee;
    // The MSB account is the store's bank detail: only someone who may
    // see the bank picks it (the server refuses anyone else).
    if (settings.bank_accounts_visible) body.msb_bank_account_id = draft.msbAccountId;
    try {
      const res = await updateMoneyServices(body);
      setDraft(draftOf(res.settings));
      setBaseline(JSON.stringify(draftOf(res.settings)));
      await afterSave(res.settings);
      setBankConfirm(false);
      toast({ message: t("money.saved"), tone: "success" });
    } catch (e2) {
      setBankConfirm(false);
      setErr(apiErrorMessage(e2, t("money.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    // noValidate: the card says what is wrong in its own words (both
    // languages) instead of the browser's bubble.
    <form noValidate onSubmit={onSubmit} className={styles.page}>
      <Card>
        <SectionTitle>
          {t("money.transfersTitle")}
          <InfoTip text={t("money.transfersTip")} />
        </SectionTitle>
        <div className={styles.grid}>
          <Field
            label={<>{t("store.federalTaxRate")}<InfoTip text={t("money.federalTaxTip")} /></>}
          >
            <Input
              type="number" step="0.01" min="0" max="100"
              value={draft.taxPct}
              onChange={(e) => setDraft((d) => ({ ...d, taxPct: e.target.value }))}
              disabled={!canEdit}
            />
          </Field>
        </div>

        <h3 className={styles.subTitle}>
          {t("money.countries")}
          <InfoTip text={t("money.countriesTip")} />
        </h3>
        <div className={styles.countryList}>
          {draft.countries.map((c, i) => (
            <span key={c} className={styles.countryChip}>
              {c}
              <Button
                type="button"
                tone="ghost"
                size="sm"
                aria-label={t("money.removeCountry", { name: c })}
                disabled={!canEdit || draft.countries.length <= 1}
                onClick={() => setDraft((d) => ({
                  ...d, countries: d.countries.filter((_, j) => j !== i),
                }))}
              >
                ×
              </Button>
            </span>
          ))}
        </div>
        <AddCountryRow
          existing={draft.countries}
          disabled={!canEdit}
          onAdd={(c) => setDraft((d) => ({ ...d, countries: [...d.countries, c] }))}
        />
      </Card>

      {/* The printed transfer receipt's logo, footer and tax ID: on for
          every store (``transfer_receipt`` is permanent). */}
      {settings.receipt_enabled && (
        <Card>
          <SectionTitle>
            {t("store.receiptTitle")}
            <InfoTip text={t("store.receiptTip")} />
          </SectionTitle>
          <div className={styles.grid}>
            <Field label={t("store.receiptLogoUrl")} hint={t("store.receiptLogoHint")}>
              <Input type="url" value={draft.logo} maxLength={500}
                onChange={(e) => setDraft((d) => ({ ...d, logo: e.target.value }))}
                disabled={!canEdit} />
            </Field>
            <Field label={t("store.receiptTaxId")}>
              <Input type="text" value={draft.taxId} maxLength={40}
                onChange={(e) => setDraft((d) => ({ ...d, taxId: e.target.value }))}
                disabled={!canEdit} />
            </Field>
            <Field label={t("store.receiptFooter")} hint={t("store.receiptFooterHint")}>
              <Input type="text" value={draft.footer} maxLength={500}
                onChange={(e) => setDraft((d) => ({ ...d, footer: e.target.value }))}
                disabled={!canEdit} />
            </Field>
          </div>
        </Card>
      )}

      <BankCard
        settings={settings}
        bank={draft.bank}
        msbAccountId={draft.msbAccountId}
        achSmall={draft.achSmall}
        canEdit={canEdit}
        onBank={(bank) => setDraft((d) => ({ ...d, bank }))}
        onAccount={(msbAccountId) => setDraft((d) => ({ ...d, msbAccountId }))}
        onAchSmall={(achSmall) => setDraft((d) => ({ ...d, achSmall }))}
      />

      {returnedOn && (
      <Card>
        <SectionTitle>
          {t("money.returnedTitle")}
          <InfoTip text={t("money.returnedTip")} />
        </SectionTitle>
        <div className={styles.grid}>
          <Field label={t("money.rcFeeLabel")} hint={t("money.rcFeeHint")}>
            <MoneyInput
              value={draft.rcFee}
              onChange={(v) => setDraft((d) => ({ ...d, rcFee: v }))}
              disabled={!canEdit}
              placeholder="0.00"
            />
          </Field>
        </div>
      </Card>
      )}

      {err && <Alert tone="error">{err}</Alert>}

      {canEdit && (
        <FormActions guard={guard}>
          <Button type="submit" busy={busy} disabled={busy || !isDirty}>
            {busy ? t("common.saving") : t("store.save")}
          </Button>
        </FormActions>
      )}
      <ConfirmDialog
        open={bankConfirm}
        title={t("money.bankChangeTitle")}
        message={(
          <>
            <p>{t("money.bankChangeMessage")}</p>
            <Field label={t("money.bankChangeSince")}>
              <DateInput value={since} onChange={(e) => setSince(e.target.value)} />
            </Field>
          </>
        )}
        confirmLabel={t("money.bankChangeConfirm")}
        busy={busy}
        onConfirm={() => { void save(); }}
        onCancel={() => setBankConfirm(false)}
      />
    </form>
  );
}

// ── Bank for money services ────────────────────────────────

/** The bank the store's money services run through (owner,
 *  2026-12-14): it says how many accounts to connect and which fee
 *  rules tag the bank's charges. No bank picked keeps the rules every
 *  store had before the setting. Part of the Transfers form (one
 *  Save). */
function BankCard({
  settings, bank, msbAccountId, achSmall, canEdit, onBank, onAccount, onAchSmall,
}: {
  settings: MoneyServicesSettings;
  bank: string;
  msbAccountId: number;
  /** Reconcile accepts an ACH pull off by up to this much in one
   *  click, onto the P&L's "ACH differences" line. */
  achSmall: number;
  canEdit: boolean;
  onBank: (key: string) => void;
  onAccount: (id: number) => void;
  onAchSmall: (v: number) => void;
}) {
  const t = useT();
  const picked = settings.banks.find((b) => b.key === bank) ?? null;
  const connected = settings.bank_accounts_connected;
  const needed = picked?.accounts.length ?? 0;
  return (
    <Card>
      <SectionTitle>
        {t("money.bankTitle")}
        <InfoTip text={t("money.bankTip")} />
      </SectionTitle>
      <div className={styles.grid}>
        <Field label={t("money.bankLabel")}>
          <Select
            value={bank}
            disabled={!canEdit}
            onChange={(e) => onBank(e.target.value)}
          >
            <option value="">{t("money.bankNone")}</option>
            {settings.banks.map((b) => (
              <option key={b.key} value={b.key}>
                {b.key === "other" ? t("money.bankOther") : b.name}
              </option>
            ))}
          </Select>
        </Field>
        {/* Which connected account is the MSB one: only for someone
            who may see the store's bank, and only once one is
            connected. */}
        {picked && settings.bank_accounts_visible && settings.bank_accounts.length > 0 && (
          <Field label={t("money.msbAccount")} tip={t("money.msbAccountHint")}>
            <Select
              value={String(msbAccountId)}
              disabled={!canEdit}
              onChange={(e) => onAccount(Number(e.target.value))}
            >
              <option value="0">{t("money.msbAccountNone")}</option>
              {settings.bank_accounts.map((a) => (
                <option key={a.id} value={String(a.id)}>
                  {a.last4 && !a.label.includes(a.last4) ? `${a.label} ••${a.last4}` : a.label}
                </option>
              ))}
            </Select>
          </Field>
        )}
        <Field label={t("money.achSmallLabel")} tip={t("money.achSmallHint")}>
          <MoneyInput
            value={achSmall}
            onChange={onAchSmall}
            disabled={!canEdit}
            placeholder="0.00"
          />
        </Field>
      </div>

      {!picked && <p className={styles.hint}>{t("money.bankNoneHint")}</p>}

      {picked && (
        <>
          <h3 className={styles.subTitle}>
            {t("money.bankAccountsTitle", { count: needed })}
          </h3>
          <ul className={styles.bankList}>
            {picked.accounts.map((label) => <li key={label}>{label}</li>)}
          </ul>
          <p className={styles.hint}>
            <Pill tone={connected >= needed ? "success" : "warning"}>
              {t("money.bankConnected", { connected, needed })}
            </Pill>
            {connected < needed && canAccess("/bank") && (
              <> <AppLink to="/bank">{t("money.bankConnect")}</AppLink></>
            )}
          </p>

          <h3 className={styles.subTitle}>{t("money.bankRulesTitle")}</h3>
          {picked.rules.length > 0 ? (
            <div className={styles.pills}>
              {picked.rules.map((r) => <Pill key={r} tone="neutral">{r}</Pill>)}
            </div>
          ) : (
            <p className={styles.hint}>{t("money.bankRulesNone")}</p>
          )}
          {picked.key === settings.msb_bank && settings.msb_bank_since && (
            <p className={styles.hint}>
              {t("money.bankSince", { date: formatDate(settings.msb_bank_since) })}
            </p>
          )}
          {picked.rules.length > 0 && canAccess("/bank/rules") && (
            <p className={styles.hint}>
              <AppLink to="/bank/rules">{t("money.bankRulesLink")}</AppLink>
            </p>
          )}
        </>
      )}
    </Card>
  );
}

/** The "type a country, press Add" row under the countries. Refuses
 *  a blank name, a comma (the list is stored comma-separated) and a
 *  name already listed, case-insensitively, with a toast; the server
 *  re-checks. */
function AddCountryRow({
  existing, disabled, onAdd,
}: {
  existing: readonly string[];
  disabled: boolean;
  onAdd: (name: string) => void;
}) {
  const toast = useToast();
  const [value, setValue] = useState("");
  const t = useT();

  function add() {
    const trimmed = value.trim();
    if (!trimmed) return;
    if (trimmed.includes(",")) {
      toast({ message: t("money.countryComma"), tone: "info" });
      return;
    }
    if (existing.some((n) => n.toLowerCase() === trimmed.toLowerCase())) {
      toast({ message: t("money.alreadyListed", { name: trimmed }), tone: "info" });
      return;
    }
    onAdd(trimmed);
    setValue("");
  }

  return (
    <div className={styles.addNameRow}>
      <Input
        type="text"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder={t("money.addCountry")}
        aria-label={t("money.newCountry")}
        maxLength={60}
        disabled={disabled}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            // Enter adds the country instead of submitting the card.
            e.preventDefault();
            add();
          }
        }}
      />
      <Button
        type="button"
        tone="secondary"
        size="sm"
        disabled={disabled || !value.trim()}
        onClick={add}
        aria-label={t("money.addCountryAria")}
      >
        {t("money.add")}
      </Button>
    </div>
  );
}

// ── Also set up elsewhere ───────────────────────────────────

/** The check cashing app to download, where the store has check
 *  cashing (owner, 2026-12-26: "download it from their login on
 *  backoffice"). */
function CheckDeskCard() {
  const t = useT();
  const features = useSessionStatus().data?.features ?? [];
  if (!features.includes(CHECK_DESK_FLAG)) return null;
  return (
    <Card>
      <SectionTitle>{t("desk.getTitle")}</SectionTitle>
      <GetCheckDesk />
    </Card>
  );
}

/** MSB setup that has a page of its own. Links only, never a second
 *  copy; each shows only to someone who may open that page. */
const ELSEWHERE: { to: string; label: MessageKey; desc: MessageKey }[] = [
  { to: "/check-cashing/settings", label: "money.elseCheckCashing", desc: "money.elseCheckCashingDesc" },
  { to: "/batches", label: "money.elseBatches", desc: "money.elseBatchesDesc" },
  { to: "/bank/rules", label: "money.elseBankRules", desc: "money.elseBankRulesDesc" },
  { to: "/account/categories", label: "money.elseCategories", desc: "money.elseCategoriesDesc" },
  { to: "/tv-display", label: "money.elseTv", desc: "money.elseTvDesc" },
];

function ElsewhereCard() {
  const t = useT();
  const features = useSessionStatus().data?.features ?? [];
  const links = ELSEWHERE.filter((l) => canAccess(l.to)
    // The check cashing app is opt-in per store.
    && (l.to !== "/check-cashing/settings" || features.includes(CHECK_DESK_FLAG)));
  if (links.length === 0) return null;
  return (
    <Card>
      <SectionTitle>
        {t("money.elsewhereTitle")}
        <InfoTip text={t("money.elsewhereTip")} />
      </SectionTitle>
      <ul className={styles.links}>
        {links.map((l) => (
          <li key={l.to}>
            <AppLink to={l.to}>{t(l.label)}</AppLink>
            <span className={styles.muted}>{t(l.desc)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

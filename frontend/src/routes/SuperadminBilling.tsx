import { useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import {
  clearStoreRetention,
  extendTrial,
  restartStoreRetention,
  retentionDryRun,
  type RetentionDryRunResponse,
} from "../api/superadmin";
import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { formatDate } from "../lib/datetime";
import {
  Alert, AppLink, Button, Card, ConfirmDialog, Disclosure, EmptyState,
  ErrorState, KpiCard, KpiGrid, Loading, PageHeader, PageShell, Pill,
  Section, useToast,
} from "../components/ui";
import styles from "./SuperadminBilling.module.css";
import { BillingTabs } from "../components/SuperadminTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import type { components } from "../api/openapi";
import { tn, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

type BillingData = components["schemas"]["SuperadminBillingOverviewResponse"];
type BillingRow = components["schemas"]["SuperadminBillingStoreRow"];

/** Stripe message statuses the webhook log stores; one added later
 *  shows as stored. */
const WEBHOOK_STATUS: Record<string, MessageKey> = {
  ok: "saBill.webhook.ok",
  signature_err: "saBill.webhook.signature_err",
  processing_err: "saBill.webhook.processing_err",
};

/** A table's model name as words: "DailyReport" → "Daily report". */
function tableWords(name: string): string {
  const words = name.replace(/([a-z0-9])([A-Z])/g, "$1 $2").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function useBillingOverview() {
  return useQuery<BillingData>({
    enabled: canDo("sa_billing.read"),
    queryKey: ["superadmin", "billing-overview"],
    queryFn: () => api<BillingData>("/api/v2/superadmin/billing-overview"),
  });
}

type Pending =
  | { kind: "extend"; row: BillingRow }
  | { kind: "keep"; storeId: number; name: string }
  | { kind: "restart"; row: BillingRow };

export default function SuperadminBilling() {
  const t = useT();
  const qc = useQueryClient();
  const { data, isLoading, isError, error, refetch } = useBillingOverview();
  const toast = useToast();
  const [dryRun, setDryRun] = useState<RetentionDryRunResponse | null>(null);
  const [dryRunBusy, setDryRunBusy] = useState(false);
  const [dryRunError, setDryRunError] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  // A refusal shows inside the open question (the page behind it is
  // covered), and the question stays so it can be tried again.
  const [pendingError, setPendingError] = useState<string | null>(null);

  function ask(next: Pending | null) {
    setPendingError(null);
    setPending(next);
  }

  async function runDryRun() {
    setDryRunBusy(true);
    setDryRunError(null);
    try {
      setDryRun(await retentionDryRun());
    } catch (err) {
      setDryRunError(apiErrorMessage(err, t("saBill.dryRunFailed")));
    } finally {
      setDryRunBusy(false);
    }
  }

  /** Do the confirmed action, then refresh every platform view
   *  (this page, the dashboard, the store lists and pages). */
  async function confirmPending() {
    if (pending == null) return;
    setBusy(true);
    try {
      if (pending.kind === "extend") {
        const res = await extendTrial(pending.row.store_id, { days: 14 });
        toast({
          message: t("saBill.addedDays", {
            name: pending.row.name, date: formatDate(res.trial_ends_at),
          }),
          tone: "success",
        });
      } else if (pending.kind === "keep") {
        await clearStoreRetention(pending.storeId);
        toast({ message: t("saBill.kept", { name: pending.name }), tone: "success" });
      } else {
        const res = await restartStoreRetention(pending.row.store_id);
        toast({
          message: t("saBill.restarted", {
            name: pending.row.name, date: formatDate(res.data_retention_until),
          }),
          tone: "success",
        });
      }
      ask(null);
      void qc.invalidateQueries({ queryKey: ["superadmin"] });
      // A preview on screen reflects the change too.
      if (dryRun) await runDryRun();
    } catch (err) {
      setPendingError(apiErrorMessage(
        err, t(pending.kind === "extend" ? "saBill.addFailed" : "saBill.failed"),
      ));
    } finally {
      setBusy(false);
    }
  }

  const addDays = (row: BillingRow) => (
    <Button
      size="sm" tone="secondary" perm="sa_store_trial.update"
      onClick={() => ask({ kind: "extend", row })}
    >
      {t("saBill.addDays")}
    </Button>
  );
  const keep = (storeId: number, name: string) => (
    <Button
      size="sm" tone="secondary" perm="sa_store_retention.update"
      onClick={() => ask({ kind: "keep", storeId, name })}
    >
      {t("saBill.keep")}
    </Button>
  );

  return (
    <PageShell gap="1.25rem">
      <PageCrumbs />
      <PageHeader
        title={navWord("Billing")}
        subtitle={t("saBill.subtitle")}
      />
      <BillingTabs />

      {isLoading && <Loading />}
      {isError && (
        <ErrorState
          message={apiErrorMessage(error, t("saBill.loadFailed"))}
          onRetry={() => { void refetch(); }}
        />
      )}

      {data && (
        <>
          <KpiGrid>
            <Tile label={t("saBill.expiringSoon")} rows={data.expiring_soon} tone="warning" />
            <Tile label={t("saBill.inGrace")} rows={data.in_grace} tone="warning" />
            <Tile label={t("saBill.trialEnded")} rows={data.trial_ended} tone="negative" />
            <Tile label={t("saBill.toDelete")} rows={data.retention_queue} tone="negative" />
            <Tile label={t("saBill.dataKept")} rows={data.data_kept} tone="warning" />
            <Tile label={t("saBill.cancels30")} rows={data.recent_cancels} tone="negative" />
          </KpiGrid>

          <div className={styles.grid}>
            <StoreList
              title={t("saBill.expiringSoon")} rows={data.expiring_soon}
              empty={t("saBill.noTrials")}
              render={(s) => (
                <>
                  <Pill tone="warning">{t("saBill.ends", { date: formatDate(s.trial_ends_at) })}</Pill>
                  {addDays(s)}
                </>
              )}
            />
            <StoreList
              title={t("saBill.inGrace")} rows={data.in_grace}
              empty={t("saBill.noGrace")}
              render={(s) => (
                <>
                  <Pill tone="warning">{t("saBill.graceEnds", { date: formatDate(s.grace_ends_at) })}</Pill>
                  {addDays(s)}
                </>
              )}
            />
          </div>

          <StoreList
            title={t("saBill.trialEnded")} hint={t("saBill.trialEndedHint")}
            rows={data.trial_ended} empty={t("saBill.noTrialEnded")}
            render={(s) => (
              <>
                <Pill tone="negative">{t("saBill.endedOn", { date: formatDate(s.grace_ends_at || s.trial_ends_at) })}</Pill>
                {addDays(s)}
              </>
            )}
          />

          <div className={styles.grid}>
            <StoreList
              title={t("saBill.toDelete")} hint={t("saBill.queueHint")}
              rows={data.retention_queue} empty={t("saBill.noQueue")}
              meta={(s) => t("saBill.deletedOn", { date: formatDate(s.data_retention_until) })}
              render={(s) => (
                <>
                  <Pill tone="negative">
                    {s.days_left == null ? "—" : tn("saBill.daysLeft", s.days_left, fmtNumber)}
                  </Pill>
                  {keep(s.store_id, s.name)}
                </>
              )}
            />
            <StoreList
              title={t("saBill.dataKept")} hint={t("saBill.keptHint")}
              rows={data.data_kept} empty={t("saBill.noKept")}
              meta={(s) => (s.canceled_at
                ? t("saBill.cancelledOn", { date: formatDate(s.canceled_at) })
                : s.slug)}
              render={(s) => (
                <Button
                  size="sm" tone="danger" perm="sa_store_retention.update"
                  onClick={() => ask({ kind: "restart", row: s })}
                >
                  {t("saBill.restart")}
                </Button>
              )}
            />
          </div>

          <StoreList
            title={t("saBill.recentCancels")} rows={data.recent_cancels}
            empty={t("saBill.noCancels")}
            meta={(s) => t("saBill.cancelledOn", { date: formatDate(s.canceled_at) })}
            render={(s) => (s.data_retention_until ? (
              <Pill tone="negative">
                {t("saBill.deletedOn", { date: formatDate(s.data_retention_until) })}
              </Pill>
            ) : (
              <Pill tone="neutral">{t("saBill.dataKept")}</Pill>
            ))}
          />

          {Object.keys(data.webhook_stats).length > 0 && (
            <Section title={t("saBill.webhooks")}>
              <Card>
                <KpiGrid minWidth="160px">
                  {Object.entries(data.webhook_stats).map(([status, count]) => (
                    <KpiCard
                      key={status}
                      label={Object.hasOwn(WEBHOOK_STATUS, status) ? t(WEBHOOK_STATUS[status]) : status}
                      value={fmtNumber(count)}
                      tone={status === "ok" ? "positive" : "negative"}
                    />
                  ))}
                </KpiGrid>
              </Card>
            </Section>
          )}

          <Section title={t("saBill.dryRunTitle")}>
            <Card>
              <p className={styles.dryRunIntro}>{t("saBill.dryRunIntro")}</p>
              <div className={styles.dryRunActions}>
                <Button
                  size="sm"
                  onClick={() => { void runDryRun(); }}
                  disabled={dryRunBusy}
                >
                  {dryRunBusy
                    ? t("saBill.running")
                    : (dryRun ? t("saBill.refresh") : t("saBill.preview"))}
                </Button>
                {dryRun && dryRun.store_count > 0 && (
                  <span className={styles.dryRunSummary}>
                    {tn("saBill.willDelete", dryRun.store_count, fmtNumber)}
                  </span>
                )}
              </div>
              {dryRunError && <Alert tone="error">{dryRunError}</Alert>}
              {dryRun && dryRun.stores.length > 0 && (
                <div className={styles.dryRunList}>
                  {dryRun.stores.map((s) => (
                    <div key={s.store_id} className={styles.dryRunStore}>
                      <StoreRow
                        storeId={s.store_id} name={s.name}
                        meta={`${t("saBill.deletionDate", { date: formatDate(s.data_retention_until) })} · ${
                          tn("saBill.records", s.row_count, fmtNumber)}`}
                      >
                        {keep(s.store_id, s.name)}
                      </StoreRow>
                      {s.row_count > 0 && (
                        <Disclosure summary={t("saBill.byTable")}>
                          <ul className={styles.tableCounts}>
                            {Object.entries(s.row_counts)
                              .filter(([, n]) => n > 0)
                              .map(([table, n]) => (
                                <li key={table}>
                                  <span>{tableWords(table)}</span>
                                  <span className={styles.mono}>{fmtNumber(n)}</span>
                                </li>
                              ))}
                          </ul>
                        </Disclosure>
                      )}
                    </div>
                  ))}
                </div>
              )}
              {dryRun && dryRun.stores.length === 0 && (
                <EmptyState title={t("saBill.nothing")} />
              )}
            </Card>
          </Section>
        </>
      )}

      <ConfirmDialog
        open={pending != null}
        title={pending == null ? "" : t(
          pending.kind === "extend" ? "saBill.addDaysTitle"
            : pending.kind === "keep" ? "saBill.keepTitle" : "saBill.restartTitle",
        )}
        message={pending == null ? ""
          : pending.kind === "extend" ? t("saBill.addDaysBody", { name: pending.row.name })
            : pending.kind === "keep" ? t("saBill.keepBody", { name: pending.name })
              : tn("saBill.restartBody", data?.retention_days ?? 0, fmtNumber, { name: pending.row.name })}
        confirmLabel={pending == null ? undefined : t(
          pending.kind === "extend" ? "saBill.addDays"
            : pending.kind === "keep" ? "saBill.keep" : "saBill.restart",
        )}
        // Starting the clock leads to deleting a store's data.
        confirmTone={pending?.kind === "restart" ? "danger" : "primary"}
        busy={busy}
        error={pendingError}
        onConfirm={() => { void confirmPending(); }}
        onCancel={() => ask(null)}
      />
    </PageShell>
  );
}

/** A count tile: amber / red while anything is listed, plain when
 *  the list is empty. */
function Tile({ label, rows, tone }: {
  label: string; rows: BillingRow[]; tone: "warning" | "negative";
}) {
  return (
    <KpiCard
      label={label}
      value={fmtNumber(rows.length)}
      tone={rows.length > 0 ? tone : "neutral"}
    />
  );
}

/** One card of stores: a title, an optional line saying what the
 *  list means, the rows (each opens the store's page) or the empty
 *  line. */
function StoreList({ title, hint, rows, empty, meta, render }: {
  title: string;
  hint?: string;
  rows: BillingRow[];
  empty: string;
  meta?: (row: BillingRow) => ReactNode;
  render: (row: BillingRow) => ReactNode;
}) {
  return (
    <Section title={title}>
      <Card>
        {hint && <p className={styles.hint}>{hint}</p>}
        {rows.length === 0 ? (
          <EmptyState title={empty} />
        ) : (
          rows.map((s) => (
            <StoreRow
              key={s.store_id} storeId={s.store_id} name={s.name || s.slug}
              meta={meta ? meta(s) : [s.slug, s.email].filter(Boolean).join(" · ")}
            >
              {render(s)}
            </StoreRow>
          ))
        )}
      </Card>
    </Section>
  );
}

/** A store's line: the whole row opens its page (the name is the
 *  link and stretches over the row, UI-STANDARDS §7 "a row click
 *  opens the row"); the buttons on the right stay their own. */
function StoreRow({ storeId, name, meta, children }: {
  storeId: number; name: string; meta?: ReactNode; children?: ReactNode;
}) {
  return (
    <div className={styles.storeRow}>
      <div className={styles.storeText}>
        <AppLink
          to={`/superadmin/stores/${storeId}/drill`} fallback="text"
          className={styles.storeLink}
        >
          {name}
        </AppLink>
        {meta != null && meta !== "" && <div className={styles.storeMeta}>{meta}</div>}
      </div>
      {children != null && <div className={styles.badge}>{children}</div>}
    </div>
  );
}

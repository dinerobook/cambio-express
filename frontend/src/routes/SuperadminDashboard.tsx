import { apiErrorMessage } from "../lib/api";
import { fmtNumber } from "../lib/formatters";
import { useSuperadminDashboard } from "../api/superadmin";
import {
  ErrorState,
  KpiCard,
  KpiGrid,
  Loading,
  PageHeader,
  PageShell,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// The platform's store counts. Revenue, signups, churn, transfer
// volume and the activity feed were taken off (owner, 2026-12-04):
// the dashboard says how many stores there are and in what state.

const STORES = "/superadmin/stores";

export default function SuperadminDashboard() {
  const t = useT();
  const { data, isLoading, isError, error, refetch } = useSuperadminDashboard();

  return (
    <PageShell gap="1.25rem">
      <PageCrumbs />

      <PageHeader
        title={navWord("Dashboard")}
        subtitle={t("saDash.subtitle")}
      />

      {isLoading && <Loading />}
      {isError && (
        <ErrorState
          message={apiErrorMessage(error, t("saDash.loadFailed"))}
          onRetry={() => { void refetch(); }}
        />
      )}

      {/* Each tile opens the Stores list narrowed to what it counts
          (audit 2026-12-17). "Turned on" is the store's switch; the
          others are its plan, so the words never contradict. */}
      {data && (
        <KpiGrid>
          <KpiCard
            label={t("saDash.totalStores")}
            value={fmtNumber(data.total_stores)}
            to={STORES}
          />
          <KpiCard
            label={t("saDash.activeStores")}
            value={fmtNumber(data.active_count)}
            tone="positive"
            to={`${STORES}?status=on`}
          />
          <KpiCard
            label={t("saStores.planTrial")}
            value={fmtNumber(data.trial_count)}
            tone="warning"
            to={`${STORES}?plan=trial`}
          />
          <KpiCard
            label={t("saStores.planPaid")}
            value={fmtNumber(data.paid_count)}
            tone="positive"
            to={`${STORES}?plan=paid`}
          />
          <KpiCard
            label={t("saStores.planCancelled")}
            value={fmtNumber(data.inactive_count)}
            tone={data.inactive_count > 0 ? "negative" : "primary"}
            to={`${STORES}?plan=inactive`}
          />
        </KpiGrid>
      )}
    </PageShell>
  );
}

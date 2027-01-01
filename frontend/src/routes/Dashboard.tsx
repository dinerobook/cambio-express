import { useState } from "react";
import { Navigate } from "react-router-dom";

import { useDashboardSummary } from "../api/dashboard";
import { useStoreInfo } from "../api/account";
import { Customize } from "../components/dashboard/Customize";
import { cardsOf, type Card as DashboardCard } from "../components/dashboard/cards";
import type { Period } from "../components/dashboard/StandardCards";
import styles from "../components/dashboard/dashboard.module.css";
import {
  AddMenu, Card, EmptyState, ErrorState, Loading, PageHeader, PageShell, Pill, TableSkeleton,
  space, type AddMenuItem,
} from "../components/ui";
import { t, useT } from "../i18n";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { homePathFor } from "../lib/home";
import { getOpenStatus, weekdayNameLong } from "../lib/datetime";

// One Dashboard for everybody (owner, 2026-12-30). The server sends
// each card to whoever holds its box and null to everyone else
// (api/Modules/Dashboard/SCENARIOS.md), so a card here asks one thing:
// did it arrive. Of those, each person picks their own (Customize;
// owner, 2027-01-01). Platform logins have their own dashboard and are sent
// there.
export default function Dashboard() {
  const t = useT();
  const identity = getCurrentIdentity();
  // Hooks must be called unconditionally before any early return —
  // the platform redirects below use `<Navigate>` to short-circuit
  // *render*, but the hook itself still fires. TanStack Query reads
  // the role from getCurrentIdentity() and skips the request for a
  // login with no store via its own `enabled` flag (see
  // useDashboardSummary in ../api/dashboard.ts).
  const [period, setPeriod] = useState<Period>(30);
  const { data, isLoading, isError, error, refetch } = useDashboardSummary();
  // Store-info lookup powers the "Open now" pill. The superadmin
  // (no store_id on the JWT) is excluded; the hook gates itself.
  const { data: storeInfo } = useStoreInfo();
  const openStatus = identity?.role !== "superadmin"
    ? getOpenStatus(
        storeInfo?.store?.store_hours,
        storeInfo?.store?.timezone,
      )
    : null;

  if (identity?.role === "superadmin") {
    return <Navigate to="/superadmin/dashboard" replace />;
  }

  if (identity?.role === "staff") {
    // Platform staff: the first page their staff role opens.
    return <Navigate to={homePathFor(identity)} replace />;
  }

  const cards = data ? cardsOf(data, { period, setPeriod }) : [];

  return (
    <PageShell>

      <PageHeader
        title={t("dash.title")}
        actions={<>
          {openStatus && <span
            title={
              openStatus.todayLabel
                ? t("transfer.outOfHoursOpen", {
                    day: weekdayNameLong(openStatus.dayIndex),
                    hours: openStatus.todayLabel,
                  })
                : t("dash.closedAllDay", { day: weekdayNameLong(openStatus.dayIndex) })
            }
          >
            <Pill tone={openStatus.open ? "accent" : "neutral"}>
              {openStatus.open ? t("dash.openNow") : t("dash.closedNow")}
            </Pill>
          </span>}
          {data && cards.length > 0 && <Customize cards={cards} choice={data.cards} />}
          {data && <AddMenu menuOnly items={addsFor(data.modules)} />}
        </>}
      />

      {isLoading && (
        <Card>
          <Loading label={t("dash.loading")} />
          <div style={{ marginTop: space.md }}>
            <TableSkeleton rows={4} cols={3} />
          </div>
        </Card>
      )}

      {isError && (
        <ErrorState
          message={
            t("dash.loadFailed", {
              reason: apiErrorMessage(error, t("dash.unknownError")),
            })
          }
          onRetry={() => refetch()}
        />
      )}

      {data && <Cards cards={cards} />}
    </PageShell>
  );
}

/** What can be added from here, for the store's own modules; AddMenu
 *  keeps the ones this person may add. */
function addsFor(modules: string[]): AddMenuItem[] {
  return [
    ...(modules.includes("module_money_services") ? [
      { label: t("dash.addTransfer"), to: "/transfers/new" },
      { label: t("dash.addBatch"), to: "/batches/new" },
      { label: t("dash.addReturnCheck"), to: "/return-checks?add=1", perm: "return_checks.create" },
    ] : []),
    ...(modules.includes("module_price_book")
      ? [{ label: t("dash.addInvoice"), to: "/purchase-invoices/new" }] : []),
  ];
}

function Cards({ cards }: { cards: DashboardCard[] }) {
  const t = useT();
  const on = cards.filter((c) => c.on);
  // No card's box, or a store whose register has not sent anything yet.
  if (cards.length === 0) {
    return <EmptyState title={t("dash.nothingYetTitle")} body={t("dash.nothingYetBody")} />;
  }
  if (on.length === 0) {
    return <EmptyState title={t("dash.allOffTitle")} body={t("dash.allOffBody")} />;
  }
  return (
    <div className={styles.grid}>
      {on.map((c) => (
        <div key={c.key} className={styles.cell} data-size={c.size} data-card={c.key}>
          {c.draw()}
        </div>
      ))}
    </div>
  );
}

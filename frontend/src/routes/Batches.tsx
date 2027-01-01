import { Navigate } from "react-router-dom";

import { getCurrentIdentity } from "../lib/auth";
import { hasPermission } from "../lib/permissions";
import { ButtonLink, Card, Empty, PageHeader, PageShell } from "../components/ui";
import { BatchesTable } from "../components/BatchesTable";
import { PageCrumbs } from "../components/PageCrumbs";
import { PageState } from "../components/PageState";
import { navWord } from "../i18n/navWords";
import { useT } from "../i18n";

// ACH batches live in Reconcile (owner, 2026-12-23: everything about
// the bank in one section), so /batches opens that tab. Someone who
// may read batches but not the bank keeps this page.

export default function Batches() {
  const t = useT();
  if (hasPermission("bank_sync", "read")) {
    return <Navigate to="/bank-transactions?tab=batches" replace />;
  }
  if (getCurrentIdentity()?.store_id == null) {
    return (
      <PageState title={navWord("ACH batches")}>
        <Empty>{t("batch.listSignIn")}</Empty>
      </PageState>
    );
  }
  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("ACH batches")}
        actions={(
          <ButtonLink to="/batches/new" tone="primary">
            {t("batch.newButton")}
          </ButtonLink>
        )}
      />
      <Card><BatchesTable /></Card>
    </PageShell>
  );
}

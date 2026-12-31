import { useState } from "react";

import { useSessionStatus, useTaxExportYears } from "../api/account";
import { downloadCsv, apiErrorMessage } from "../lib/api";
import {
  Alert, Button, Card, DateInput, Field, PageHeader, PageShell,
  Section, Select,
} from "../components/ui";
import styles from "./AdminDataExport.module.css";
import {
  daysAgoIso, storeNow, todayIso,
} from "../lib/datetime";
import { PageCrumbs } from "../components/PageCrumbs";
import { canAccess, canDo } from "../lib/access";
import { useHasMsb } from "../lib/useHasMsb";
import { tNodes, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

const REPORTS_PATH = "/app/reports";

// /app/admin/data-export — single hub for every authed CSV /
// ZIP download the admin can pull. Catalogs the scattered
// export endpoints (customers, tax pack, transfers) with
// inline pickers so the operator doesn't have to remember
// which page hosts which download.
//
// Useful for GDPR-style data-portability requests + new-store
// onboarding ("show me what I'll be able to get back out").
//
// No access, no control: a download the viewer's sign-in would be
// refused (the customer directory, time clock and audit log for an
// accountant) is not shown at all. The money services' files
// (customers, transfers, their reports) go with their switch (owner,
// 2026-12-30: the switch takes every page of its business). The tax
// pack has each business's own files; the Retail P&L in it asks for its
// own box, so a shop's pack is not shown without that box.

export default function AdminDataExport() {
  const t = useT();
  const msb = useHasMsb();
  const retail = (useSessionStatus().data?.features ?? [])
    .includes("module_day_close") && canDo("retail_pl.read");
  const taxYears = useTaxExportYears();

  // Tax-pack year picker. Default to last year (matches the
  // standalone /app/admin/tax-export page).
  const [taxYear, setTaxYear] = useState<number | null>(null);
  const [taxBusy, setTaxBusy] = useState(false);
  const [taxErr, setTaxErr] = useState("");

  // Customers CSV — one-click, no picker.
  const [customersBusy, setCustomersBusy] = useState(false);
  const [customersErr, setCustomersErr] = useState("");

  // Transfers CSV — date range picker. Default to last 30 days.
  const today = todayIso();
  const lastMonth = daysAgoIso(30);
  const [transFrom, setTransFrom] = useState(lastMonth);
  const [transTo,   setTransTo]   = useState(today);
  const [transBusy, setTransBusy] = useState(false);
  const [transErr,  setTransErr]  = useState("");

  // Journal-entries CSV (P1-8) — same default window as transfers.
  const [journalFrom, setJournalFrom] = useState(lastMonth);
  const [journalTo,   setJournalTo]   = useState(today);
  const [journalBusy, setJournalBusy] = useState(false);
  const [journalErr,  setJournalErr]  = useState("");

  // Time-clock entries CSV — same default window as transfers.
  const [tcFrom, setTcFrom] = useState(lastMonth);
  const [tcTo,   setTcTo]   = useState(today);
  const [tcBusy, setTcBusy] = useState(false);
  const [tcErr,  setTcErr]  = useState("");

  // Audit log CSV — one click, no picker (server applies
  // the same filters as the audit page on its own).
  const [auditBusy, setAuditBusy] = useState(false);
  const [auditErr,  setAuditErr]  = useState("");

  const resolvedTaxYear = taxYear
    ?? taxYears.data?.default_year
    ?? storeNow().getFullYear() - 1;

  async function onDownloadTaxPack() {
    setTaxBusy(true); setTaxErr("");
    try {
      await downloadCsv(
        `/api/v2/admin/tax-export.zip?year=${resolvedTaxYear}`,
        `tax-pack-${resolvedTaxYear}.zip`,
      );
    } catch (e) {
      setTaxErr(apiErrorMessage(e, t("export.failed")));
    } finally {
      setTaxBusy(false);
    }
  }

  async function onDownloadCustomers() {
    setCustomersBusy(true); setCustomersErr("");
    try {
      await downloadCsv(
        "/api/v2/customers/export.csv",
        `customers-${today}.csv`,
      );
    } catch (e) {
      setCustomersErr(apiErrorMessage(e, t("export.failed")));
    } finally {
      setCustomersBusy(false);
    }
  }

  async function onDownloadTransfers() {
    setTransBusy(true); setTransErr("");
    try {
      // ``store_ids`` is required by the reports CSV endpoint
      // — leave it empty so the server falls back to the JWT
      // principal's own store.
      const url = `/api/v2/reports/transfers.csv`
        + `?from=${encodeURIComponent(transFrom)}`
        + `&to=${encodeURIComponent(transTo)}`
        + `&store_ids=`;
      await downloadCsv(url, `transfers-${transFrom}-to-${transTo}.csv`);
    } catch (e) {
      setTransErr(apiErrorMessage(e, t("export.failed")));
    } finally {
      setTransBusy(false);
    }
  }

  async function onDownloadJournal() {
    setJournalBusy(true); setJournalErr("");
    try {
      const url = `/api/v2/reports/journal-entries.csv`
        + `?from=${encodeURIComponent(journalFrom)}`
        + `&to=${encodeURIComponent(journalTo)}`
        + `&store_ids=`;
      await downloadCsv(url, `journal-entries-${journalFrom}-to-${journalTo}.csv`);
    } catch (e) {
      setJournalErr(apiErrorMessage(e, t("export.failed")));
    } finally {
      setJournalBusy(false);
    }
  }

  async function onDownloadTimeClock() {
    setTcBusy(true); setTcErr("");
    try {
      const url = `/api/v2/admin/timeclock.csv`
        + `?from=${encodeURIComponent(tcFrom)}`
        + `&to=${encodeURIComponent(tcTo)}`;
      await downloadCsv(url, `timeclock-${tcFrom}-to-${tcTo}.csv`);
    } catch (e) {
      setTcErr(apiErrorMessage(e, t("export.failed")));
    } finally {
      setTcBusy(false);
    }
  }

  async function onDownloadAuditLog() {
    setAuditBusy(true); setAuditErr("");
    try {
      await downloadCsv(
        "/api/v2/admin/audit-log.csv",
        `audit-log-${today}.csv`,
      );
    } catch (e) {
      setAuditErr(apiErrorMessage(e, t("export.failed")));
    } finally {
      setAuditBusy(false);
    }
  }

  return (
    <PageShell maxWidth="56rem">

      <PageCrumbs />

      <PageHeader title={navWord("Data export")} />

      {(msb || retail) && (
      <Card>
        <Section
          title={t("export.taxTitle")}
          tip={t(!retail ? "export.taxIntro"
            : msb ? "export.taxIntroBoth" : "export.taxIntroShop")}
        >
          {taxErr && (
            <Alert tone="error">{taxErr}</Alert>
          )}
          <div className={styles.exportRow}>
            <div className={styles.exportText}>
              <div className={styles.exportName}>{t("export.taxName")}</div>
              <div className={styles.exportDesc}>
                {t("export.taxDesc")}
              </div>
            </div>
            <div className={styles.exportControls}>
              <Field label={t("export.year")} style={{ minWidth: "10rem" }}>
                <Select
                  value={resolvedTaxYear}
                  onChange={(e) => setTaxYear(Number(e.target.value))}
                  disabled={taxYears.isLoading || !taxYears.data}
                >
                  {(taxYears.data?.years ?? [resolvedTaxYear]).map((y) => (
                    <option key={y} value={y}>{y}</option>
                  ))}
                </Select>
              </Field>
              <Button
                tone="primary"
                onClick={() => { void onDownloadTaxPack(); }}
                busy={taxBusy} disabled={taxBusy}
              >
                {taxBusy ? t("export.building") : t("export.downloadZip")}
              </Button>
            </div>
          </div>
        </Section>
      </Card>
      )}

      {msb && canDo("customers.update") && (
        <Card>
          <Section title={t("export.custTitle")} tip={t("export.custIntro")}>
            {customersErr && (
              <Alert tone="error">{customersErr}</Alert>
          )}
          <div className={styles.exportRow}>
            <div className={styles.exportText}>
              <div className={styles.exportName}>{t("export.custName")}</div>
              <div className={styles.exportDesc}>
                {t("export.custDesc")}
              </div>
            </div>
            <div className={styles.exportControls}>
              <Button
                tone="primary"
                onClick={() => { void onDownloadCustomers(); }}
                busy={customersBusy} disabled={customersBusy}
              >
                {customersBusy ? t("export.preparing") : t("export.downloadCsv")}
              </Button>
            </div>
          </div>
        </Section>
      </Card>
      )}

      {msb && (
      <Card>
        <Section title={t("export.transTitle")} tip={t("export.transIntro")}>
          {transErr && (
            <Alert tone="error">{transErr}</Alert>
          )}
          <div className={styles.exportRow}>
            <div className={styles.exportText}>
              <div className={styles.exportName}>{t("export.transName")}</div>
              <div className={styles.exportDesc}>
                {t("export.last30")}
              </div>
            </div>
            <div className={styles.exportControls}>
              <Field label={t("export.from")} style={{ minWidth: "9rem" }}>
                <DateInput
                  value={transFrom}
                  onChange={(e) => setTransFrom(e.target.value)}
                />
              </Field>
              <Field label={t("export.to")} style={{ minWidth: "9rem" }}>
                <DateInput
                  value={transTo}
                  onChange={(e) => setTransTo(e.target.value)}
                />
              </Field>
              <Button
                tone="primary"
                onClick={() => { void onDownloadTransfers(); }}
                busy={transBusy} disabled={transBusy}
              >
                {transBusy ? t("export.preparing") : t("export.downloadCsv")}
              </Button>
            </div>
          </div>
        </Section>
      </Card>
      )}

      <Card>
        <Section title={t("export.journalTitle")} tip={t("export.journalIntro")}>
          {journalErr && (
            <Alert tone="error">{journalErr}</Alert>
          )}
          <div className={styles.exportRow}>
            <div className={styles.exportText}>
              <div className={styles.exportName}>{t("export.journalName")}</div>
              <div className={styles.exportDesc}>
                {t("export.last30")}
              </div>
            </div>
            <div className={styles.exportControls}>
              <Field label={t("export.from")} style={{ minWidth: "9rem" }}>
                <DateInput
                  value={journalFrom}
                  onChange={(e) => setJournalFrom(e.target.value)}
                />
              </Field>
              <Field label={t("export.to")} style={{ minWidth: "9rem" }}>
                <DateInput
                  value={journalTo}
                  onChange={(e) => setJournalTo(e.target.value)}
                />
              </Field>
              <Button
                tone="primary"
                onClick={() => { void onDownloadJournal(); }}
                busy={journalBusy} disabled={journalBusy}
              >
                {journalBusy ? t("export.preparing") : t("export.downloadCsv")}
              </Button>
            </div>
          </div>
        </Section>
      </Card>

      {canAccess("/admin/timeclock") && (
        <Card>
          <Section title={t("export.tcTitle")} tip={t("export.tcIntro")}>
            {tcErr && (
              <Alert tone="error">{tcErr}</Alert>
          )}
          <div className={styles.exportRow}>
            <div className={styles.exportText}>
              <div className={styles.exportName}>{t("export.tcName")}</div>
              <div className={styles.exportDesc}>
                {t("export.last30")}
              </div>
            </div>
            <div className={styles.exportControls}>
              <Field label={t("export.from")} style={{ minWidth: "9rem" }}>
                <DateInput
                  value={tcFrom}
                  onChange={(e) => setTcFrom(e.target.value)}
                />
              </Field>
              <Field label={t("export.to")} style={{ minWidth: "9rem" }}>
                <DateInput
                  value={tcTo}
                  onChange={(e) => setTcTo(e.target.value)}
                />
              </Field>
              <Button
                tone="primary"
                onClick={() => { void onDownloadTimeClock(); }}
                busy={tcBusy} disabled={tcBusy}
              >
                {tcBusy ? t("export.preparing") : t("export.downloadCsv")}
              </Button>
            </div>
          </div>
        </Section>
      </Card>
      )}

      {canAccess("/admin/audit-log") && (
        <Card>
          <Section title={t("export.auditTitle")} tip={t(msb ? "export.auditIntro" : "export.auditIntroShop")}>
            {auditErr && (
              <Alert tone="error">{auditErr}</Alert>
          )}
          <div className={styles.exportRow}>
            <div className={styles.exportText}>
              <div className={styles.exportName}>{t("export.auditName")}</div>
              <div className={styles.exportDesc}>
                {t(msb ? "export.auditDesc" : "export.auditDescShop")}
              </div>
            </div>
            <div className={styles.exportControls}>
              <Button
                tone="primary"
                onClick={() => { void onDownloadAuditLog(); }}
                busy={auditBusy} disabled={auditBusy}
              >
                {auditBusy ? t("export.preparing") : t("export.downloadCsv")}
              </Button>
            </div>
          </div>
        </Section>
      </Card>
      )}

      {msb && (
      <Card>
        <Section title={t("export.moreTitle")}>
          <p className={styles.intro}>
            {tNodes("export.moreIntro", { path: <code>{REPORTS_PATH}</code> })}
          </p>
        </Section>
      </Card>
      )}
    </PageShell>
  );
}



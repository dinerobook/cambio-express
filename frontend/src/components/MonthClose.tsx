import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  closeMonth, monthlyLineName, reopenMonth, type MonthCloseInfo,
} from "../api/monthly";
import { Alert, Button, ConfirmDialog, Disclosure, InfoTip, useToast } from "./ui";
import { ApiError, apiErrorMessage } from "../lib/api";
import { formatDateTime } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { tn, useT } from "../i18n";
import styles from "./MonthClose.module.css";

// Closing a month of the P&L (Monthly INVARIANTS "Closing a month"): it
// keeps the figures it was closed with until somebody who holds the box
// (`month_close.update`, the Admin's by default) reopens it.

/** The server's `code` on a refusal. */
function refusalCode(e: unknown): string {
  const body = e instanceof ApiError ? e.body as { detail?: { code?: string } } | null : null;
  return body?.detail?.code ?? "";
}

/** Everything that shows the month: its statement, tally, the ranges
 *  and the dashboards. */
function useMonthMoved() {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: ["monthly"] });
    void client.invalidateQueries({ queryKey: ["dashboard"] });
  };
}

export function CloseMonthButton({ year, month, label }: {
  year: number; month: number; label: string;
}) {
  const t = useT();
  const toast = useToast();
  const moved = useMonthMoved();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // The month has nothing to be tallied against: asked once more.
  const [noTally, setNoTally] = useState(false);

  function shut() {
    setOpen(false);
    setErr(null);
    setNoTally(false);
  }

  async function confirm() {
    setBusy(true);
    setErr(null);
    try {
      await closeMonth(year, month, noTally);
      moved();
      toast({ message: t("close.done", { month: label }), tone: "success" });
      shut();
    } catch (e) {
      if (refusalCode(e) === "no_tally") setNoTally(true);
      else setErr(apiErrorMessage(e, t("close.failed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Button size="sm" tone="secondary" perm="month_close.update" onClick={() => setOpen(true)}>
        {t("close.button")}
      </Button>
      <ConfirmDialog
        open={open}
        title={t("close.title", { month: label })}
        message={t(noTally ? "close.noTally" : "close.ask")}
        confirmLabel={t(noTally ? "close.anyway" : "close.button")}
        onConfirm={() => { void confirm(); }}
        onCancel={shut}
        busy={busy}
        error={err}
      />
    </>
  );
}

export function ClosedMonthNotice({ year, month, label, close, labels }: {
  year: number; month: number; label: string;
  close: MonthCloseInfo;
  /** The store's own name per P&L line. */
  labels: Record<string, string>;
}) {
  const t = useT();
  const toast = useToast();
  const moved = useMonthMoved();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function confirm() {
    setBusy(true);
    setErr(null);
    try {
      await reopenMonth(year, month);
      moved();
      toast({ message: t("close.reopened", { month: label }), tone: "success" });
      setOpen(false);
    } catch (e) {
      setErr(apiErrorMessage(e, t("close.reopenFailed")));
    } finally {
      setBusy(false);
    }
  }

  const changes = close.changes ?? [];
  return (
    <Alert tone={changes.length > 0 ? "warning" : "info"}>
      <div className={styles.head}>
        <span data-testid="month-closed" className={styles.who}>
          <strong>{t(close.tallied ? "close.closed" : "close.closedNoTally")}</strong>
          <InfoTip text={t("close.tip")} />
          <span className="ds-muted">
            {close.closed_by
              ? t("close.by", { name: close.closed_by, when: formatDateTime(close.closed_at) })
              : formatDateTime(close.closed_at)}
          </span>
        </span>
        <Button size="sm" tone="secondary" perm="month_close.update" onClick={() => setOpen(true)}>
          {t("close.reopen")}
        </Button>
      </div>
      {changes.length > 0 && (
        <Disclosure summary={tn("close.changed", changes.length, fmtNumber)}>
          <ul className={styles.changes}>
            {changes.map((c) => (
              <li key={c.line}>
                {t("close.change", {
                  line: c.name || monthlyLineName(c.line, labels[c.line]),
                  was: fmtMoney2(c.was), now: fmtMoney2(c.now),
                })}
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
      <ConfirmDialog
        open={open}
        title={t("close.reopenTitle", { month: label })}
        message={t("close.reopenAsk")}
        confirmLabel={t("close.reopen")}
        onConfirm={() => { void confirm(); }}
        onCancel={() => { setOpen(false); setErr(null); }}
        busy={busy}
        error={err}
      />
    </Alert>
  );
}

import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  clearLotterySheet, saveLotterySheet, useLotterySheet, type LotterySheet,
  type LotterySheetRow, type LotterySheetWrite,
} from "../api/lottery";
import { apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { formatDate, isIsoDay, todayIso } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, Card, ConfirmDialog, DateInput, ErrorState, FormActions,
  KpiCard, KpiGrid, Loading, MoneyInput, Section, useToast,
} from "./ui";
import { RegisterFigure } from "./RegisterFigure";
import { useT, type MessageKey } from "../i18n";
import styles from "./LotteryDaySheet.module.css";

// The Lottery page's Day sheet tab (owner, 2026-12-15; Modisoft's
// "Lotto Ticket Sales" screen). Every day the store types the lottery
// terminal's receipt; the register's lottery departments show under
// each figure, and the difference is the lottery over / short, which
// the Daily book adds to its own. The rules live on the server
// (`api/Modules/Lottery/Services/day_sheet.py`).

type Key = "online_sales" | "net_cashes" | "inst_cashes" | "settlements"
  | "adjustments" | "commissions";

const FIELDS: { key: Key; label: MessageKey }[] = [
  { key: "online_sales", label: "lot.sheet.onlineSales" },
  { key: "net_cashes", label: "lot.sheet.netCashes" },
  { key: "inst_cashes", label: "lot.sheet.instCashes" },
  { key: "settlements", label: "lot.sheet.settlements" },
  { key: "adjustments", label: "lot.sheet.adjustments" },
  { key: "commissions", label: "lot.sheet.commissions" },
];

type Draft = Record<Key, number> & { settlements_register: number | null };

function draftOf(sheet: LotterySheet): Draft {
  const v = sheet.values;
  return {
    online_sales: (v.online_sales ?? 0) / 100,
    net_cashes: (v.net_cashes ?? 0) / 100,
    inst_cashes: (v.inst_cashes ?? 0) / 100,
    settlements: (v.settlements ?? 0) / 100,
    adjustments: (v.adjustments ?? 0) / 100,
    commissions: (v.commissions ?? 0) / 100,
    settlements_register: sheet.settlements_register == null
      ? null : sheet.settlements_register / 100,
  };
}

const cents = (dollars: number) => Math.round(dollars * 100);

function same(a: Draft, b: Draft): boolean {
  return (Object.keys(a) as (keyof Draft)[]).every((k) => a[k] === b[k]);
}

export default function LotteryDaySheet() {
  const t = useT();
  const toast = useToast();
  const qc = useQueryClient();
  const [day, setDay] = useState(todayIso());
  const query = useLotterySheet(day);
  const sheet = query.data;
  // Only what the person changed and has not saved; the rest is the
  // saved sheet, so a fresh answer needs no copying.
  const [edits, setEdits] = useState<Partial<Draft>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  // The lottery over / short is part of the Daily book's: a locked day
  // is view only here too.
  const locked = sheet?.is_locked ?? false;
  const canSave = canDo("lottery.create") && !locked;

  const saved = sheet ? draftOf(sheet) : null;
  const draft: Draft | null = saved ? { ...saved, ...edits } : null;
  const edit = (changed: Partial<Draft>) => {
    setError(null);
    setEdits((prev) => ({ ...prev, ...changed }));
  };
  const dirty = draft != null && saved != null && !same(draft, saved);
  const guard = useUnsavedGuard(dirty && !busy);

  function pickDay(next: string) {
    // A date box emptied on the way to another day: keep this one.
    if (!isIsoDay(next)) return;
    // Another day would drop what is typed for this one.
    guard.confirmLeave(() => {
      setEdits({});
      setError(null);
      setDay(next);
    });
  }

  function kept(next: LotterySheet) {
    qc.setQueryData(["lottery", "sheet", day], next);
    setEdits({});
    // The Daily book and the Retail P&L count the lottery over / short.
    void qc.invalidateQueries({ queryKey: ["storebook"] });
    void qc.invalidateQueries({ queryKey: ["retail-pl"] });
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!draft || !saved || !dirty || busy) return;
    // Only what was changed here: a figure somebody else saved in the
    // meantime stays theirs.
    const body: LotterySheetWrite = {};
    for (const key of Object.keys(draft) as (keyof Draft)[]) {
      const value = key === "settlements_register" ? draft[key] || null : draft[key];
      if (value !== saved[key]) body[key] = value == null ? null : cents(value);
    }
    // Back to what was saved: nothing to send, and no receipt of zeros
    // on a day nobody typed.
    if (Object.keys(body).length === 0) {
      setEdits({});
      return;
    }
    setBusy(true);
    setError(null);
    try {
      kept(await saveLotterySheet(day, body));
      toast({ message: t("lot.sheet.saved"), tone: "success" });
    } catch (err) {
      setError(apiErrorMessage(err, t("lot.sheet.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function clearDay() {
    setBusy(true);
    setError(null);
    try {
      kept(await clearLotterySheet(day));
      toast({ message: t("lot.sheet.cleared"), tone: "success" });
    } catch (err) {
      setError(apiErrorMessage(err, t("lot.sheet.saveFailed")));
    } finally {
      setBusy(false);
      setClearing(false);
    }
  }

  const rows = new Map<string, LotterySheetRow>(
    (sheet?.rows ?? []).map((r) => [r.key, r]),
  );
  const payouts = rows.get("payouts");
  const hasRegister = (sheet?.rows ?? []).some((r) => r.own_cents != null);

  // Balance and over / short follow the typing. A day nobody typed has
  // nothing to compare, so it has no over / short (the server's rule)
  // until a figure is typed; nor has one the register says nothing for.
  const live = draft && sheet ? liveFigures(draft, sheet, sheet.saved || dirty) : null;

  return (
    <Section
      title={t("lot.tabSheet")}
      tip={t("lot.sheet.intro")}
      actions={
        <div className={styles.dayBox}>
          <DateInput
            aria-label={t("lot.sheet.date")}
            value={day}
            disabled={busy}
            onChange={(e) => pickDay(e.target.value)}
          />
        </div>
      }
    >
      {query.isLoading && <Loading />}
      {query.isError && (
        <ErrorState
          message={t("lot.sheet.loadFailed")}
          onRetry={() => { void query.refetch(); }}
        />
      )}
      {sheet && draft && live && (
        <form onSubmit={onSubmit} className={styles.form}>
          {locked && <Alert tone="info">{t("lot.sheet.locked")}</Alert>}
          {!hasRegister && <Alert tone="info">{t("lot.sheet.noRegister")}</Alert>}
          <KpiGrid>
            <KpiCard
              label={t("lot.sheet.balance")}
              value={fmtMoney2(live.balance / 100)}
              sub={t("lot.sheet.balanceSub")}
            />
            <KpiCard
              label={t("lot.sheet.overShort")}
              value={live.overShort == null ? "—" : fmtMoney2(live.overShort / 100)}
              tone={live.overShort == null ? undefined
                : live.overShort < 0 ? "negative" : live.overShort > 0 ? "warning" : "positive"}
              colorValue={live.overShort != null}
              sub={t("lot.sheet.overShortSub")}
            />
          </KpiGrid>
          <Card>
            <div className={styles.rows}>
              {FIELDS.map(({ key, label }) => {
                const row = rows.get(key) ?? (
                  key === "inst_cashes" ? payouts : undefined
                );
                const isSettlements = key === "settlements";
                const registerCents = isSettlements && draft.settlements_register != null
                  ? cents(draft.settlements_register)
                  : row?.own_cents;
                const receiptCents = row?.key === "payouts"
                  ? cents(draft.net_cashes + draft.inst_cashes)
                  : cents(draft[key]);
                return (
                  <div key={key} className={styles.row}>
                    <span className={styles.label}>{t(label)}</span>
                    <div className={styles.box}>
                      <MoneyInput
                        aria-label={t(label)}
                        value={draft[key]}
                        disabled={!canSave || busy}
                        fullWidth dense
                        // The receipt's adjustments can be below zero.
                        allowNegative={key === "adjustments"}
                        onChange={(v) => edit({ [key]: v })}
                      />
                    </div>
                    {row && registerCents != null && (
                      <RegisterFigure
                        className={styles.reg}
                        value={fmtMoney2(registerCents / 100)}
                        text={t(
                          row.key === "payouts" ? "lot.sheet.registerPayouts" : "lot.sheet.register",
                          { amount: fmtMoney2(registerCents / 100) },
                        )}
                        differs={registerCents !== receiptCents}
                      />
                    )}
                  </div>
                );
              })}
              <div className={styles.row}>
                <span className={styles.label}>{t("lot.sheet.settlementsRegister")}</span>
                <div
                  className={styles.box}
                  // Left empty (0 is an empty box here): the register's
                  // figure again, never a typed nothing. Not while
                  // typing, or the box fills itself under the cursor.
                  onBlur={() => {
                    if (draft.settlements_register === 0) edit({ settlements_register: null });
                  }}
                >
                  <MoneyInput
                    aria-label={t("lot.sheet.settlementsRegister")}
                    value={draft.settlements_register ?? (rows.get("settlements")?.own_cents ?? 0) / 100}
                    disabled={!canSave || busy}
                    fullWidth dense
                    onChange={(v) => edit({ settlements_register: v })}
                  />
                </div>
                {draft.settlements_register != null && canSave && (
                  <div className={styles.reset}>
                    <Button
                      tone="ghost" size="sm" disabled={busy}
                      onClick={() => edit({ settlements_register: null })}
                    >
                      {t("lot.sheet.useRegister")}
                    </Button>
                  </div>
                )}
              </div>
            </div>
          </Card>
          {error && <Alert tone="error">{error}</Alert>}
          {canSave && (
            <FormActions guard={guard}>
              {sheet.saved && (
                <Button
                  tone="danger" disabled={busy}
                  onClick={() => setClearing(true)}
                >
                  {t("lot.sheet.clear")}
                </Button>
              )}
              <Button
                tone="secondary" disabled={!dirty || busy}
                onClick={() => { setEdits({}); setError(null); }}
              >
                {t("permEditor.discard")}
              </Button>
              <Button type="submit" busy={busy} disabled={!dirty || busy}>
                {t("common.saveChanges")}
              </Button>
            </FormActions>
          )}
        </form>
      )}
      <ConfirmDialog
        open={clearing}
        title={t("lot.sheet.clearTitle", { date: formatDate(day) })}
        message={t("lot.sheet.clearBody")}
        confirmLabel={t("lot.sheet.clear")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void clearDay(); }}
        onCancel={() => setClearing(false)}
      />
    </Section>
  );
}

/** Balance and over / short from what is typed now (the server's rule,
 *  `day_sheet`, so the page tracks the typing before a save). With
 *  `compare` false (nothing saved or typed for the day), or with no
 *  register figure at all, there is no over / short, as on the server. */
function liveFigures(draft: Draft, sheet: LotterySheet, compare: boolean) {
  const v = {
    online_sales: cents(draft.online_sales), net_cashes: cents(draft.net_cashes),
    inst_cashes: cents(draft.inst_cashes), settlements: cents(draft.settlements),
    adjustments: cents(draft.adjustments), commissions: cents(draft.commissions),
  };
  const balance = v.online_sales - v.net_cashes - v.inst_cashes
    + v.settlements + v.adjustments - v.commissions;
  const receipt: Record<string, number> = {
    ...v, payouts: v.net_cashes + v.inst_cashes,
  };
  let overShort: number | null = null;
  for (const row of compare ? sheet.rows : []) {
    const register = row.key === "settlements" && draft.settlements_register != null
      ? cents(draft.settlements_register) : row.own_cents;
    const paid = receipt[row.key];
    if (register == null || paid === undefined) continue;
    // Money taken in: the register over the receipt is over. Prizes
    // paid out: the other way round.
    const taken = row.key === "online_sales" || row.key === "settlements";
    overShort = (overShort ?? 0) + (taken ? register - paid : paid - register);
  }
  return { balance, overShort };
}

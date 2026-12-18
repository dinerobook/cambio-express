import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  saveLotterySheet, useLotterySheet, type LotterySheet, type LotterySheetRow,
} from "../api/lottery";
import { apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { todayIso } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, Card, DateInput, ErrorState, FormActions, KpiCard, KpiGrid,
  Loading, MoneyInput, Section, useToast,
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
  const canSave = canDo("lottery.create");

  const saved = sheet ? draftOf(sheet) : null;
  const draft: Draft | null = saved ? { ...saved, ...edits } : null;
  const setDraft = (next: Draft) => { setError(null); setEdits(next); };
  const dirty = draft != null && saved != null && !same(draft, saved);
  const guard = useUnsavedGuard(dirty && !busy);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!draft || !dirty || busy) return;
    setBusy(true);
    setError(null);
    try {
      const next = await saveLotterySheet(day, {
        online_sales: cents(draft.online_sales),
        net_cashes: cents(draft.net_cashes),
        inst_cashes: cents(draft.inst_cashes),
        settlements: cents(draft.settlements),
        adjustments: cents(draft.adjustments),
        commissions: cents(draft.commissions),
        settlements_register: draft.settlements_register == null
          ? null : cents(draft.settlements_register),
      });
      qc.setQueryData(["lottery", "sheet", day], next);
      setEdits({});
      // The Daily book adds the lottery over / short to its own.
      void qc.invalidateQueries({ queryKey: ["storebook", "day"] });
      toast({ message: t("lot.sheet.saved"), tone: "success" });
    } catch (err) {
      setError(apiErrorMessage(err, t("lot.sheet.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const rows = new Map<string, LotterySheetRow>(
    (sheet?.rows ?? []).map((r) => [r.key, r]),
  );
  const payouts = rows.get("payouts");

  // Balance and over / short follow the typing. A day nobody typed has
  // nothing to compare, so its over / short stays 0 (the server's rule)
  // until a figure is typed.
  const live = draft && sheet ? liveFigures(draft, sheet, sheet.saved || dirty) : null;

  return (
    <Section
      title={t("lot.tabSheet")}
      actions={
        <DateInput
          aria-label={t("lot.sheet.date")}
          value={day}
          // Save or discard first: another day would drop what is typed.
          disabled={dirty || busy}
          onChange={(e) => { setEdits({}); setError(null); setDay(e.target.value); }}
        />
      }
    >
      <p className={styles.intro}>{t("lot.sheet.intro")}</p>
      {query.isLoading && <Loading />}
      {query.isError && (
        <ErrorState
          message={t("lot.sheet.loadFailed")}
          onRetry={() => { void query.refetch(); }}
        />
      )}
      {sheet && draft && live && (
        <form onSubmit={onSubmit} className={styles.form}>
          <KpiGrid>
            <KpiCard
              label={t("lot.sheet.balance")}
              value={fmtMoney2(live.balance / 100)}
              sub={t("lot.sheet.balanceSub")}
            />
            <KpiCard
              label={t("lot.sheet.overShort")}
              value={fmtMoney2(live.overShort / 100)}
              tone={live.overShort < 0 ? "negative" : live.overShort > 0 ? "warning" : "positive"}
              colorValue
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
                  : row?.register_cents;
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
                        onChange={(v) => setDraft({ ...draft, [key]: v })}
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
                <div className={styles.box}>
                  <MoneyInput
                    aria-label={t("lot.sheet.settlementsRegister")}
                    value={draft.settlements_register ?? (rows.get("settlements")?.register_cents ?? 0) / 100}
                    disabled={!canSave || busy}
                    fullWidth dense
                    onChange={(v) => setDraft({ ...draft, settlements_register: v })}
                  />
                </div>
                {draft.settlements_register != null && canSave && (
                  <div className={styles.reset}>
                    <Button
                      tone="ghost" size="sm" disabled={busy}
                      onClick={() => setDraft({ ...draft, settlements_register: null })}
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
    </Section>
  );
}

/** Balance and over / short from what is typed now (the server's rule,
 *  `day_sheet`, so the page tracks the typing before a save). With
 *  `compare` false (nothing saved or typed for the day) the over /
 *  short is 0, as on the server. */
function liveFigures(draft: Draft, sheet: LotterySheet, compare: boolean) {
  const v = {
    online_sales: cents(draft.online_sales), net_cashes: cents(draft.net_cashes),
    inst_cashes: cents(draft.inst_cashes), settlements: cents(draft.settlements),
    adjustments: cents(draft.adjustments), commissions: cents(draft.commissions),
  };
  const balance = v.online_sales - v.net_cashes - v.inst_cashes
    + v.settlements + v.adjustments - v.commissions;
  let overShort = 0;
  for (const row of compare ? sheet.rows : []) {
    if (row.key === "online_sales") overShort += row.register_cents - v.online_sales;
    else if (row.key === "settlements") {
      const reg = draft.settlements_register == null
        ? row.register_cents : cents(draft.settlements_register);
      overShort += reg - v.settlements;
    } else if (row.key === "net_cashes") overShort += v.net_cashes - row.register_cents;
    else if (row.key === "inst_cashes") overShort += v.inst_cashes - row.register_cents;
    else if (row.key === "payouts") {
      overShort += v.net_cashes + v.inst_cashes - row.register_cents;
    }
  }
  return { balance, overShort };
}

import { useState } from "react";

import { achDaysLabel, type AchPullDetail, type AchPullRow } from "../api/batches";
import { formatDate, formatDayLabel } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { useT } from "../i18n";
import { Alert, Button, Checkbox, ModalActions, Pill } from "./ui";
import styles from "./AchAutoReconcile.module.css";

// Which sales days a pull took, when a person says so (owner,
// 2026-12-30; Batches CLAUDE.md "A person says which days a pull
// took"): a company late around a holiday takes two pulls' days at
// once. The server keeps every day in exactly one pull and only
// suggests; nothing here moves a day by itself.

/** "The bank took $36,838.69 on Dec 29. Dec 23 to Dec 28 adds up to
 *  $36,841.74.  [Use these days]" */
export function AchDaysSuggested({ suggestion, busy, onUse }: {
  suggestion: NonNullable<AchPullDetail["suggestion"]>;
  busy: boolean;
  onUse: () => void;
}) {
  const t = useT();
  return (
    <Alert tone="info">
      <div className={styles.suggestion}>
        <span>
          {t("ach.daysSuggested", {
            amount: fmtMoney2(suggestion.bank_amount), date: formatDate(suggestion.bank_date),
            days: achDaysLabel(suggestion.days), expected: fmtMoney2(suggestion.expected),
          })}
        </span>
        <Button size="sm" perm="batches.update" busy={busy} onClick={onUse}>
          {t("ach.daysUse")}
        </Button>
      </div>
    </Alert>
  );
}

/** Tick the sales days the pull took; the expected amount follows.
 *  The last thing in the popup while it is open: its buttons are the
 *  popup's. */
export function AchDaysPicker({ pull, choices, bankAmount, busy, onSave, onCancel }: {
  pull: AchPullRow;
  choices: AchPullDetail["day_choices"];
  /** What the bank took, when a bank row is known. */
  bankAmount: number | null;
  busy: boolean;
  onSave: (days: string[]) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const [ticked, setTicked] = useState(
    () => new Set(choices.filter((c) => c.in_pull).map((c) => c.day)));
  const picked = choices.filter((c) => ticked.has(c.day));
  const expected = picked.reduce((sum, c) => sum + Math.round(c.total * 100), 0) / 100;
  const same = choices.every((c) => c.in_pull === ticked.has(c.day));

  const where = (c: (typeof choices)[number]) => {
    if (c.pull_day == null) return t("ach.dayNever");
    return t(c.taken ? "ach.dayTaken" : "ach.dayIn", { day: formatDate(c.pull_day) });
  };

  return (
    <>
      <p className={`ds-muted ${styles.lead}`}>{t("ach.daysPick")}</p>
      <div className="ds-table-scroll">
        <table className={styles.table}>
          <tbody>
            {choices.map((c) => (
              <tr key={c.day}>
                <td>
                  <div className={styles.dayCell}>
                    <Checkbox checked={ticked.has(c.day)} disabled={busy || c.taken}
                      onChange={(on) => setTicked((cur) => {
                        const next = new Set(cur);
                        if (on) next.add(c.day); else next.delete(c.day);
                        return next;
                      })}>
                      {formatDayLabel(c.day)}
                      {!c.has_book && <> <Pill tone="warning">{t("ach.noBook")}</Pill></>}
                    </Checkbox>
                    {!c.in_pull && <span className="ds-muted">{where(c)}</span>}
                  </div>
                </td>
                <td className={`${styles.num} ds-mono`}>{fmtMoney2(c.total)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td><strong>{t("ach.expected")}</strong></td>
              <td className={`${styles.num} ds-mono`}><strong>{fmtMoney2(expected)}</strong></td>
            </tr>
            {bankAmount != null && (
              <>
                <tr>
                  <td>{t("ach.inBank")}</td>
                  <td className={`${styles.num} ds-mono`}>{fmtMoney2(bankAmount)}</td>
                </tr>
                <tr>
                  <td>{t("ach.daysOff")}</td>
                  <td className={`${styles.num} ds-mono`}>{fmtMoney2(bankAmount - expected)}</td>
                </tr>
              </>
            )}
          </tfoot>
        </table>
      </div>
      {picked.length === 0 && (
        <Alert tone="info">{t("ach.daysNone", { company: pull.company })}</Alert>
      )}
      <ModalActions>
        <Button tone="secondary" disabled={busy} onClick={onCancel}>{t("common.cancel")}</Button>
        <Button perm="batches.update" busy={busy} disabled={same}
          onClick={() => onSave(picked.map((c) => c.day))}>
          {t("ach.daysSave")}
        </Button>
      </ModalActions>
    </>
  );
}

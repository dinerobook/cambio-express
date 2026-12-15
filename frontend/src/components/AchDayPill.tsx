import { ACH_STATUS_TONES, type AchDayState, type AchStream } from "../api/batches";
import { formatDate } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { useT, type MessageKey } from "../i18n";
import { Pill } from "./ui";
import styles from "./AchAutoReconcile.module.css";

// The daily book's ACH pill (owner's pick, 2026-12-14): on each
// company row of the Services box, whether that company's ACH pull
// for the day reached the bank. It only READS the match the ACH
// batches page made (api/Modules/Batches/CLAUDE.md); it never
// writes the daily book. Nothing shows while the pull is not due,
// when the store has ACH auto-reconcile off, or without batches.read.

const PILL_KEYS: Partial<Record<AchDayState["status"], MessageKey>> = {
  reconciled: "ach.pillInBank",
  accepted: "ach.pillInBank",
  by_hand: "ach.pillInBank",
  review: "ach.pillReview",
  changed: "ach.pillChanged",
  not_seen: "ach.pillNotSeen",
};

export function AchDayPill({
  states, company, stream,
}: {
  states: AchDayState[];
  company: string;
  stream: AchStream;
}) {
  const t = useT();
  const s = states.find(
    (x) => x.stream === stream && x.company.toLowerCase() === company.toLowerCase(),
  );
  const key = s ? PILL_KEYS[s.status] : undefined;
  if (!s || !key) return null;
  const date = formatDate(s.bank_date ?? s.bank_day);
  const title = s.difference
    ? t("ach.pillTitle", { company: s.company, date: formatDate(s.bank_day), amount: fmtMoney2(s.difference) })
    : undefined;
  return (
    <span className={styles.pill} title={title}>
      <Pill tone={ACH_STATUS_TONES[s.status]}>{t(key, { date })}</Pill>
    </span>
  );
}

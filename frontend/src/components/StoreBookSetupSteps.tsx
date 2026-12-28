import type { StoreBookAccounts } from "../api/storebook";
import { useMissingDepartmentNumbers } from "../api/dayclose";
import { canDo } from "../lib/access";
import { fmtNumber } from "../lib/formatters";
import { waitingDepartments } from "../lib/storeBookLines";
import { Button, ButtonLink, Card } from "./ui";
import { tn, useT } from "../i18n";
import styles from "./StoreBookSetupSteps.module.css";

// What is still to do before the register can fill the Daily book, in
// the order to do it (2026-12-22: a first-time person of 70 could not
// tell what the Chart of accounts page wanted from them; it had four
// counters instead). Three steps, each said in one sentence; a step
// with nothing left shows a tick and no button, and only the first one
// left has the bright button: that is the one to press now.

export default function StoreBookSetupSteps({
  data, onShowWaiting, onOpenPayments,
}: {
  data: StoreBookAccounts;
  onShowWaiting: () => void;
  onOpenPayments: () => void;
}) {
  const t = useT();
  const canAdd = canDo("departments.create");
  const numbers = useMissingDepartmentNumbers(canAdd);
  // null = not known (this person may not ask, or the answer failed):
  // the step is left out, never ticked, but for a store with no
  // department at all.
  const missing = canAdd ? numbers.data?.numbers.length ?? null : null;
  // A new store: the register cannot fill a day without them, so it is
  // never "everything is set up" (its payment types are, from the start).
  const noDepartments = data.departments.length === 0;
  const waiting = waitingDepartments(data).length;
  const unplaced = data.payment_types.filter((p) => p.place == null).length;
  // A store that deleted all six it started with.
  const noPayments = data.payment_types.length === 0;

  if (canAdd && numbers.isLoading) return null;

  const next = missing || noDepartments ? "numbers" : waiting ? "lines" : "payments";
  const tone = (key: string) => (key === next ? "primary" : "secondary");

  const steps = [
    ...(missing == null && !noDepartments ? [] : [{
      key: "numbers", left: missing || (noDepartments ? 1 : 0),
      todo: missing
        ? tn("coa.steps.numbers", missing, fmtNumber) : t("coa.steps.numbersNone"),
      done: t("coa.steps.numbersDone"),
      // Only for a person who can add one there.
      action: canAdd && (
        <ButtonLink to="/account/departments" tone={tone("numbers")}>
          {t("coa.steps.numbersGo")}
        </ButtonLink>
      ),
    }]),
    ...(noDepartments ? [] : [{
      key: "lines", left: waiting,
      todo: tn("coa.steps.lines", waiting, fmtNumber),
      done: t("coa.steps.linesDone"),
      action: (
        <Button tone={tone("lines")} onClick={onShowWaiting}>
          {t("coa.steps.linesGo")}
        </Button>
      ),
    }]),
    {
      key: "payments", left: noPayments ? 1 : unplaced,
      todo: noPayments
        ? t("coa.steps.paymentsNone") : tn("coa.steps.payments", unplaced, fmtNumber),
      done: t("coa.steps.paymentsDone"),
      action: (
        <Button tone={tone("payments")} onClick={onOpenPayments}>
          {t("coa.steps.paymentsGo")}
        </Button>
      ),
    },
  ];
  const allDone = steps.every((s) => s.left === 0)
    && data.last_close?.problem !== "departments";

  return (
    <Card padding="0">
      <section aria-labelledby="coa-steps">
        <h2 id="coa-steps" className={styles.title}>
          {allDone ? t("coa.steps.allDone") : t("coa.steps.title")}
        </h2>
        {!allDone && (
          <ol className={styles.steps}>
            {steps.map((s, i) => (
              <li key={s.key} className={styles.step} data-done={s.left === 0 || undefined}>
                <span className={styles.mark} aria-hidden="true">
                  {s.left === 0 ? <TickIcon /> : i + 1}
                </span>
                <span className={styles.text}>{s.left === 0 ? s.done : s.todo}</span>
                {s.left > 0 && s.action
                  && <span className={styles.action}>{s.action}</span>}
              </li>
            ))}
          </ol>
        )}
      </section>
    </Card>
  );
}

function TickIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="3" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  );
}

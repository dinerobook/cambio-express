import { useEffect, useRef, useState, type FormEvent } from "react";

import { updateDepartment, type Department } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { fmtNumber } from "../lib/formatters";
import { showFirstError } from "../lib/showFirstError";
import { useDepartmentAnswer } from "../lib/useDepartmentAnswer";
import { useDepartmentTax } from "../lib/useDepartmentTax";
import DepartmentAnswerFields from "./DepartmentAnswerFields";
import { DepartmentTaxFields } from "./DepartmentTaxFields";
import { Alert, Button, useToast } from "./ui";
import { t, tn, useT } from "../i18n";
import styles from "./DepartmentsToAnswer.module.css";

/** "22 are done. 3 need you." (owner, 2026-12-23): the departments
 *  whose name leaves a doubt, or whose commission nobody said
 *  (`needs`), asked one at a time. What is
 *  done is never asked again; "Not now" puts one off until the next
 *  visit. */
export function DepartmentsToAnswer({ departments, onSaved }: {
  departments: Department[];
  /** After each save: the list and the books fetch again. */
  onSaved: () => void;
}) {
  useT(); // re-render on a language switch
  // Answered or put off in this visit. A row leaves the moment it is
  // saved, before the list is back from the server.
  const [passed, setPassed] = useState<ReadonlySet<number>>(new Set());
  const [answered, setAnswered] = useState<ReadonlySet<number>>(new Set());
  const open = departments.filter((d) => d.needs != null && !answered.has(d.id));
  const next = open.find((d) => !passed.has(d.id));
  if (open.length === 0) return null;
  const done = departments.length - open.length;
  return (
    <div className={styles.card} role="region" aria-label={t("dept.ask.aria")}>
      <p className={styles.head}>
        {done > 0 && <span>{tn("dept.ask.done", done, fmtNumber)} </span>}
        <strong>{tn("dept.ask.left", open.length, fmtNumber)}</strong>
      </p>
      {next ? (
        <AskOne
          key={next.id} department={next}
          moveFocus={passed.size + answered.size > 0}
          onLater={() => setPassed(new Set([...passed, next.id]))}
          onSaved={() => { setAnswered(new Set([...answered, next.id])); onSaved(); }}
        />
      ) : (
        <div>
          <Button size="sm" onClick={() => setPassed(new Set())}>
            {t("dept.ask.now")}
          </Button>
        </div>
      )}
    </div>
  );
}

const WHY = {
  kind: "dept.ask.whyKind", commission: "dept.ask.whyCommission",
} as const;

function AskOne({ department, moveFocus, onLater, onSaved }: {
  department: Department;
  /** Take the focus: the one before it was just answered. */
  moveFocus: boolean;
  onLater: () => void;
  onSaved: () => void;
}) {
  const answer = useDepartmentAnswer({
    name: department.name, existing: department,
  });
  const tax = useDepartmentTax(answer, department);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (moveFocus) head.current?.focus();
    // Once, as it opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const taxed = tax.check();
    const said = answer.check();
    if (said == null || taxed == null) {
      showFirstError(e.currentTarget);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await updateDepartment(department.id, {
        ...said, is_taxable: taxed.is_taxable, tax_rate: taxed.tax_rate ?? 0,
      });
      toast({ message: t("dept.ask.saved", { name: department.name }), tone: "success" });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("dept.saveFailed")));
      setBusy(false);
    }
  }

  return (
    <form className={`ds-form--roomy ${styles.ask}`} onSubmit={onSubmit} noValidate>
      <div>
        <h3 className={styles.name} tabIndex={-1} ref={head}>
          {department.name}
          {department.pos_codes.length > 0 && (
            <span className={styles.number}>
              {t("dept.ask.number", { code: department.pos_codes.join(", ") })}
            </span>
          )}
        </h3>
        {department.needs && <p className={styles.why}>{t(WHY[department.needs])}</p>}
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      <DepartmentAnswerFields answer={answer} disabled={busy}>
        <DepartmentTaxFields tax={tax} existing={department} disabled={busy} />
      </DepartmentAnswerFields>
      <div className={styles.buttons}>
        <Button type="submit" size="lg" busy={busy} disabled={busy || !answer.settled}>
          {t("dept.ask.save")}
        </Button>
        <Button type="button" size="lg" tone="secondary" disabled={busy} onClick={onLater}>
          {t("dept.ask.later")}
        </Button>
      </div>
    </form>
  );
}

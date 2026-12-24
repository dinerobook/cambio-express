import type { ReactNode } from "react";

import { todayIso } from "../lib/datetime";
import { groupExample, groupName, groupNameOf } from "../lib/departmentTypes";
import type { DepartmentAnswer } from "../lib/useDepartmentAnswer";
import {
  Alert, Button, Checkbox, DateInput, ErrorState, Field, InfoTip, Input, Select,
} from "./ui";
import { useT } from "../i18n";
import styles from "./DepartmentAnswerFields.module.css";

/** The five types, one select box. Its own part, so a form can put it
 *  beside another box. */
export function DepartmentTypeField({ answer, disabled = false }: {
  answer: DepartmentAnswer;
  disabled?: boolean;
}) {
  const t = useT();
  const picked = answer.groups.find((g) => g.key === answer.group);
  return (
    <Field
      label={t("dept.typePick.label")} required error={answer.errors.type}
      hint={answer.guessed ? t("dept.typePick.guessed")
        : answer.unclear ? t("dept.typePick.unclear")
          : (picked && groupExample(picked)) || undefined}
    >
      <Select
        value={answer.group} disabled={disabled}
        onChange={(e) => answer.pick(e.target.value)}
      >
        {!picked && <option value="">{t("common.selectPlaceholder")}</option>}
        {answer.groups.map((g) => (
          <option key={g.key} value={g.key}>{groupName(g)}</option>
        ))}
      </Select>
    </Field>
  );
}

/** What a department is: its type, the box that type opens, and the
 *  "Negative department" tick (owner, 2026-12-23). */
export default function DepartmentAnswerFields({
  answer, disabled = false, typeApart = false, children,
}: {
  answer: DepartmentAnswer;
  disabled?: boolean;
  /** The form draws `DepartmentTypeField` itself. */
  typeApart?: boolean;
  /** The box Merchandise opens (Taxable / Non taxable), where the form
   *  has one. */
  children?: ReactNode;
}) {
  const t = useT();
  const looksLike = answer.looksLike;
  return (
    <div className={styles.answer}>
      {answer.failed && (
        <ErrorState message={t("dept.typePick.loadFailed")} onRetry={answer.retry} />
      )}
      {!typeApart && <DepartmentTypeField answer={answer} disabled={disabled} />}
      {looksLike && (
        <Alert tone="warning">
          <span className={styles.looksLike}>
            {t("dept.typePick.looksLike", {
              type: groupNameOf(looksLike, answer.groups),
            })}
            <Button
              type="button" size="sm" tone="secondary" disabled={disabled}
              onClick={() => answer.pick(looksLike)}
            >
              {t("dept.typePick.use", { type: groupNameOf(looksLike, answer.groups) })}
            </Button>
          </span>
        </Alert>
      )}
      {children}
      {answer.hasCommission && (
        <div className={styles.pair}>
          <Field
            label={t("dept.commission.rate")} tip={t("dept.commission.tip")}
            hint={t("dept.commission.hint")}
            error={answer.errors.commission} required
          >
            <Input
              type="text" inputMode="decimal" maxLength={8} disabled={disabled}
              value={answer.percentText} className={styles.percent}
              onChange={(e) => answer.setPercent(e.target.value)}
            />
          </Field>
          {answer.dated && (
            <Field
              label={t("dept.commission.since")} hint={t("dept.commission.sinceHint")}
              error={answer.errors.since}
            >
              <DateInput
                value={answer.since} disabled={disabled}
                isDayDisabled={(day) => day > todayIso()}
                onChange={(e) => answer.setSince(e.target.value)}
              />
            </Field>
          )}
        </div>
      )}
      <div>
        <span className={styles.negative}>
          <Checkbox
            checked={answer.negative} onChange={answer.setNegative} disabled={disabled}
          >
            {t("dept.negative")}
          </Checkbox>
          <InfoTip text={t("dept.negativeTip")} />
        </span>
        {answer.looksNegative && (
          <p className={styles.note}>{t("dept.negativeLooks")}</p>
        )}
      </div>
    </div>
  );
}

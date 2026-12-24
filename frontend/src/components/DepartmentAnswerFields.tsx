import { useState } from "react";

import { groupExample, groupName } from "../lib/departmentTypes";
import {
  LINE_NEW, LINE_TYPE, MERCHANDISE, NONE, lineNaming, wayOfLine, type Way,
} from "../lib/storeBookLines";
import type { StoreBookAccounts } from "../api/storebook";
import type { DepartmentAnswer } from "../lib/useDepartmentAnswer";
import DepartmentBookLine from "./DepartmentBookLine";
import { Button, Checkbox, ChoiceCards, ErrorState, Field, Input } from "./ui";
import { useT } from "../i18n";
import styles from "./DepartmentAnswerFields.module.css";

/** "What is this department?" with what follows from the answer, in
 *  words: where the money goes and what the store keeps. Nobody picks
 *  In or Out. */
export default function DepartmentAnswerFields({ answer, name, disabled = false }: {
  answer: DepartmentAnswer;
  name: string;
  disabled?: boolean;
}) {
  const t = useT();
  return (
    <div className={styles.answer}>
      {answer.failed && (
        <ErrorState message={t("dept.kind.loadFailed")} onRetry={answer.retry} />
      )}
      <ChoiceCards
        label={t("dept.kind.label")}
        value={answer.group?.key ?? ""}
        onChange={answer.pick}
        disabled={disabled}
        error={answer.errors.kind}
        hint={answer.guessed ? t("dept.kind.guessed")
          : answer.unclear ? t("dept.kind.unclear") : undefined}
        options={answer.groups.map((g) => ({
          value: g.key, label: groupName(g), example: groupExample(g),
        }))}
      />
      {answer.accounts && answer.type !== "" && (
        // A new answer starts folded again.
        <GoesTo
          key={answer.type} answer={answer} accounts={answer.accounts}
          name={name} disabled={disabled}
        />
      )}
      {answer.hasCommission && (
        <div className={styles.commission}>
          <Checkbox checked={answer.keeps} onChange={answer.setKeeps} disabled={disabled}>
            {t("dept.commission.keep")}
          </Checkbox>
          {answer.keeps && (
            <Field
              label={t("dept.commission.rate")} tip={t("dept.commission.tip")}
              error={answer.errors.commission} required
            >
              <Input
                type="text" inputMode="decimal" maxLength={8} disabled={disabled}
                value={answer.percentText} className={styles.percent}
                onChange={(e) => answer.setPercent(e.target.value)}
              />
            </Field>
          )}
        </div>
      )}
    </div>
  );
}

function GoesTo({ answer, accounts, name, disabled }: {
  answer: DepartmentAnswer;
  accounts: StoreBookAccounts;
  name: string;
  disabled: boolean;
}) {
  const t = useT();
  const [changing, setChanging] = useState(false);
  const { line, follows } = answer;
  const key = line.line === LINE_TYPE ? follows ?? NONE : line.line;
  const way: Way = key === LINE_NEW
    ? (answer.takesOut ? "out" : "in") : wayOfLine(accounts, key);
  const where = key === LINE_NEW ? line.name
    : key === MERCHANDISE ? t("dept.line.merchandise")
      : key === NONE ? t("dept.line.none")
        : lineNaming(accounts).get(key) ?? key;
  if (changing) {
    return (
      <div className={styles.lineForm}>
        <DepartmentBookLine
          data={accounts} value={line} onChange={answer.setLine}
          follows={follows} departmentName={name} error={answer.errors.line}
        />
      </div>
    );
  }
  return (
    <div className={styles.goesTo}>
      <p className={styles.goesText}>
        <span className="ds-muted">{t("dept.goes.label")}</span>{" "}
        <strong>{where}</strong>
        {key === LINE_NEW && <> {t("dept.goes.new")}</>}
        {way && (
          <span className={styles.way}>
            {way === "in" ? t("dept.goes.in") : t("dept.goes.out")}
          </span>
        )}
      </p>
      <Button
        type="button" tone="secondary" size="sm" disabled={disabled}
        aria-label={t("dept.goes.changeAria")} onClick={() => setChanging(true)}
      >
        {t("dept.goes.change")}
      </Button>
    </div>
  );
}

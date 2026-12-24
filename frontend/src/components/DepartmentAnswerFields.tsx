import { ratePercentText, type MoneyWay } from "../lib/departmentTypes";
import { LINE_NEW, MERCHANDISE, NONE, lineNaming } from "../lib/storeBookLines";
import type { DepartmentAnswer } from "../lib/useDepartmentAnswer";
import { Checkbox, ChoiceCards, ErrorState, Field, Input } from "./ui";
import { useT } from "../i18n";
import styles from "./DepartmentAnswerFields.module.css";

/** In or Out, and is a commission kept: all a store says about where a
 *  department's money goes (owner, 2026-12-23). What follows from it is
 *  shown under them, never asked. */
export default function DepartmentAnswerFields({ answer, disabled = false }: {
  answer: DepartmentAnswer;
  disabled?: boolean;
}) {
  const t = useT();
  return (
    <div className={styles.answer}>
      {answer.failed && (
        <ErrorState message={t("dept.way.loadFailed")} onRetry={answer.retry} />
      )}
      <ChoiceCards<MoneyWay>
        label={t("dept.way.label")}
        value={answer.way}
        onChange={answer.pick}
        disabled={disabled}
        error={answer.errors.way}
        hint={answer.guessed ? t("dept.way.guessed")
          : answer.unclear ? t("dept.way.unclear") : undefined}
        options={[
          { value: "in", label: t("dept.way.in"), example: t("dept.way.inEx") },
          { value: "out", label: t("dept.way.out"), example: t("dept.way.outEx") },
        ]}
      />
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
      <Result answer={answer} />
    </div>
  );
}

/** Where the money shows, in words: the Daily book and the P&L. */
function Result({ answer }: { answer: DepartmentAnswer }) {
  const t = useT();
  const { accounts, lands, onPl, way } = answer;
  if (way === "" || (accounts == null && onPl == null)) return null;
  const line = lands === LINE_NEW ? answer.lineName
    : lands === MERCHANDISE ? t("dept.line.merchandise")
      : accounts ? lineNaming(accounts).get(lands) ?? lands : "";
  return (
    <dl className={styles.result}>
      {accounts && lands !== "" && (
        <div>
          <dt>{t("dept.result.book")}</dt>
          <dd>
            {lands === NONE ? t("dept.line.none") : (
              <>
                {way === "in" ? t("dept.way.inShort") : t("dept.way.outShort")}
                {" · "}{line}{lands === LINE_NEW && ` ${t("dept.result.new")}`}
              </>
            )}
          </dd>
        </div>
      )}
      {onPl && (
        <div>
          <dt>{t("dept.result.pl")}</dt>
          <dd>
            {onPl.kind === "part"
              ? t("dept.pl.part", { rate: ratePercentText(onPl.rate) })
              : t(`dept.pl.${onPl.kind}`)}
          </dd>
        </div>
      )}
    </dl>
  );
}

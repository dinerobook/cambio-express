import { useState, type FormEvent } from "react";

import {
  createDepartment, updateDepartment, type Department,
  type MissingDepartmentNumber,
} from "../api/dayclose";
import { ApiError, apiErrorMessage } from "../lib/api";
import { showFirstError } from "../lib/showFirstError";
import { useDepartmentAnswer } from "../lib/useDepartmentAnswer";
import { useDepartmentTax } from "../lib/useDepartmentTax";
import DepartmentAnswerFields, { DepartmentTypeField } from "./DepartmentAnswerFields";
import { DepartmentTaxFields } from "./DepartmentTaxFields";
import {
  Alert, Button, Checkbox, Field, InfoTip, Input, Modal, ModalActions,
  SectionTitle, Select,
} from "./ui";
import styles from "./DepartmentModal.module.css";
import { t, useT } from "../i18n";

// The one popup a department is added and changed in: on Setup →
// Departments, and where an item belongs to a department the store does
// not have yet: a purchase invoice (DepartmentPicker.tsx) and the item's
// own page.

// Passport's own starting product code: general merchandise.
const NACS_START = "400";

const POS_CODE = /^[0-9A-Za-z]{1,20}$/;
const NACS_CODE = /^[0-9A-Za-z]{0,10}$/;

/** "4, 104" → ["4", "104"]; commas or spaces separate, blanks drop. */
function parsePosCodes(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[\s,]+/)) {
    const code = part.trim();
    if (code && !out.includes(code)) out.push(code);
  }
  return out;
}

/** Add a department, or change one: the fields of Gilbarco's Department
 *  Maintenance and no other (owner, 2026-12-23), plus its type. */
export function DepartmentModal({
  open, existing, prefill, departments, onClose, onDone,
}: {
  open: boolean;
  existing: Department | null;
  prefill: MissingDepartmentNumber | null;
  departments: Department[];
  onClose: () => void;
  onDone: (saved: Department) => void;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={open}
      onClose={onClose}
      size="lg"
      title={existing ? t("dept.editTitle", { name: existing.name }) : t("dept.addTitle")}
    >
      {open && (
        // Keyed remount resets the form per open/target — prefill
        // via initializers, no state-sync effect needed.
        <DepartmentForm
          key={existing?.id ?? `new-${prefill?.code ?? ""}`}
          existing={existing}
          prefill={prefill}
          departments={departments}
          onClose={onClose}
          onDone={onDone}
        />
      )}
    </Modal>
  );
}

const AGE_CHOICES = ["", "18", "21"];

function DepartmentForm({
  existing, prefill = null, departments, onClose, onDone,
}: {
  existing: Department | null;
  prefill?: MissingDepartmentNumber | null;
  departments: Department[];
  onClose: () => void;
  onDone: (saved: Department) => void;
}) {
  useT(); // re-render on a language switch
  const [name, setName] = useState(existing?.name ?? prefill?.name ?? "");
  const [posText, setPosText] = useState(
    existing?.pos_codes.join(", ") ?? prefill?.code ?? "",
  );
  // Its type, the negative tick and the commission.
  const answer = useDepartmentAnswer({ name, existing });
  const tax = useDepartmentTax(answer, existing);
  const [ebt, setEbt] = useState(existing?.is_ebt ?? false);
  const [discountable, setDiscountable] = useState(existing?.is_discountable ?? false);
  const [departmentKey, setDepartmentKey] = useState(existing?.is_department_key ?? false);
  const [couponKey, setCouponKey] = useState(existing?.is_coupon_key ?? false);
  const [tillReport, setTillReport] = useState(existing?.on_till_report ?? false);
  const [minAge, setMinAge] = useState(existing?.min_age ? String(existing.min_age) : "");
  const [nacs, setNacs] = useState(existing?.nacs_code ?? NACS_START);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const [posError, setPosError] = useState<string | null>(null);
  const [nacsError, setNacsError] = useState<string | null>(null);

  const ageChoices = minAge && !AGE_CHOICES.includes(minAge)
    ? [...AGE_CHOICES, minAge] : AGE_CHOICES;

  function checkName(text: string): string | null {
    const typed = text.trim().toLowerCase();
    if (typed === "") return t("dept.nameNeeded");
    const taken = departments.find(
      (d) => d.id !== existing?.id && d.name.toLowerCase() === typed,
    );
    return taken ? t("deptImport.problem.name_taken", { name: taken.name }) : null;
  }

  function checkPos(text: string): string | null {
    const codes = parsePosCodes(text);
    const bad = codes.find((c) => !POS_CODE.test(c));
    if (bad) return t("dept.posInvalid", { code: bad });
    for (const code of codes) {
      const owner = departments.find(
        (d) => d.id !== existing?.id && d.pos_codes.includes(code),
      );
      if (owner) return t("dept.posTaken", { code, name: owner.name });
    }
    return null;
  }

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    e.stopPropagation(); // never a form behind the popup
    const form = e.currentTarget;
    const nameErr = checkName(name);
    const pErr = checkPos(posText);
    const nErr = NACS_CODE.test(nacs.trim()) ? null : t("dept.nacsInvalid");
    setNameError(nameErr);
    setPosError(pErr);
    setNacsError(nErr);
    const taxed = tax.check();
    const said = answer.check();
    if (nameErr || pErr || nErr || taxed == null || said == null) {
      showFirstError(form);
      return;
    }
    setBusy(true);
    setError(null);
    const common = {
      name: name.trim(),
      ...said,
      is_taxable: taxed.is_taxable,
      nacs_code: nacs.trim(),
      pos_codes: parsePosCodes(posText),
      is_ebt: ebt,
      is_discountable: discountable,
      is_department_key: departmentKey,
      is_coupon_key: couponKey,
      on_till_report: tillReport,
    };
    try {
      const saved = existing
        ? await updateDepartment(existing.id, {
          ...common,
          // 0 clears the age limit and the tax (PATCH semantics).
          min_age: minAge === "" ? 0 : Number(minAge),
          tax_rate: taxed.tax_rate ?? 0,
        })
        : await createDepartment({
          ...common,
          min_age: minAge === "" ? null : Number(minAge),
          tax_rate: taxed.tax_rate,
        });
      onDone(saved.department);
    } catch (err) {
      const message = apiErrorMessage(err, t("dept.saveFailed"));
      // A register number held by another department belongs under
      // that field, not in a banner.
      if (err instanceof ApiError && err.status === 409 && /^POS dept no/.test(err.message)) {
        setPosError(message);
      } else {
        setError(message);
      }
      showFirstError(form);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form ds-form--roomy" noValidate>
      {error && (
        <div data-save-error tabIndex={-1}><Alert tone="error">{error}</Alert></div>
      )}
      <div className={styles.formGrid}>
        <div className={styles.full}>
          <Field label={t("common.name")} error={nameError} required>
            <Input
              type="text" value={name} maxLength={80} autoFocus
              onChange={(e) => { setName(e.target.value); setNameError(null); }}
            />
          </Field>
        </div>
        <Field
          label={
            <>
              {t("dept.posNo")}
              <InfoTip text={t("dept.posTip")} />
            </>
          }
          hint={t("dept.posHint")}
          error={posError}
        >
          <Input
            type="text" inputMode="numeric" value={posText} maxLength={200}
            className={styles.code}
            onChange={(e) => { setPosText(e.target.value); setPosError(null); }}
            onBlur={() => setPosError(checkPos(posText))}
          />
        </Field>
        <DepartmentTypeField answer={answer} />
        <div className={styles.full}>
          {existing?.wrong_way && answer.asSaved && (
            <Alert tone="warning">
              {answer.negative ? t("dept.wrongWay.out") : t("dept.wrongWay.in")}
            </Alert>
          )}
          <DepartmentAnswerFields answer={answer} typeApart>
            <DepartmentTaxFields tax={tax} existing={existing} />
          </DepartmentAnswerFields>
        </div>

        {/* The rest of Gilbarco's Department Maintenance screen, in its
            words, all in sight (owner, 2026-12-23). */}
        <div className={styles.group}>
          <SectionTitle tip={t("dept.registerTip")}>{t("dept.register")}</SectionTitle>
        </div>
        <Field label={t("dept.minAge")}>
          <Select value={minAge} onChange={(e) => setMinAge(e.target.value)}>
            {ageChoices.map((a) => (
              <option key={a || "none"} value={a}>
                {a ? t("dept.agePlus", { age: a }) : t("dept.noRestriction")}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label={
            <>
              {t("dept.nacs")}
              <InfoTip text={t("dept.nacsTip")} />
            </>
          }
          error={nacsError}
        >
          <Input
            type="text" inputMode="numeric" value={nacs} maxLength={10}
            className={styles.code}
            onChange={(e) => { setNacs(e.target.value); setNacsError(null); }}
          />
        </Field>
        <div className={styles.checkGrid}>
          <Checkbox checked={ebt} onChange={setEbt}>{t("dept.ebt")}</Checkbox>
          <Checkbox checked={discountable} onChange={setDiscountable}>
            {t("dept.discountable")}
          </Checkbox>
          <Checkbox checked={departmentKey} onChange={setDepartmentKey}>
            {t("dept.departmentKey")}
          </Checkbox>
          <Checkbox checked={couponKey} onChange={setCouponKey}>
            {t("dept.couponKey")}
          </Checkbox>
          <Checkbox checked={tillReport} onChange={setTillReport}>
            {t("dept.tillReport")}
          </Checkbox>
        </div>
      </div>
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy || !answer.settled}>
          {existing ? t("common.saveChanges") : t("dept.addButton")}
        </Button>
      </ModalActions>
    </form>
  );
}

import { useState, type FormEvent } from "react";

import {
  addStoreBookLine, updateStoreBookLine, type StoreBookAccounts,
  type StoreBookLineCategory, type StoreBookLineColumn,
  type StoreBookLineRow, type StoreBookLineSource,
} from "../api/storebook";
import { useDepartmentTypes } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { typeName } from "../lib/departmentTypes";
import { useT } from "../i18n";
import {
  COLUMN_CATEGORY, LINE_CATEGORIES, LINE_COLUMNS, LINE_SOURCES, codeFromName,
} from "../lib/storeBookLines";
import {
  Alert, Button, Checkbox, Disclosure, Field, Input, Modal, ModalActions, Select,
  Textarea,
} from "./ui";
import styles from "./StoreBookLinesSetup.module.css";

// Add or change one of the store's own Daily book lines: its name and
// column, and its account (phase 3 of the owner's retail engine,
// 2026-12-10): the code formulas name it by, its category, whether it
// counts in its column's total, and where its figure comes from —
// typed / its departments, a formula, or another line's figure on the
// day before. One form for Add and Edit (UI-STANDARDS: one shared form
// per thing). The server checks the formula (unknown code, a loop) and
// answers 422 in words, shown under the form.

const NAME_MAX = 40;
const CODE_MAX = 30;
const FORMULA_MAX = 500;

const OPERATORS = ["+", "-", "×", "÷", "(", ")"];

export default function StoreBookLineForm({
  open, line, lines, names, onClose, onSaved,
}: {
  open: boolean;
  /** The line to change; null adds one. */
  line: StoreBookLineRow | null;
  /** Every line of the sheet, for the formula's codes. */
  lines: StoreBookLineRow[];
  names: Map<string, string>;
  onClose: () => void;
  onSaved: (next: StoreBookAccounts, name: string) => void;
}) {
  const t = useT();
  return (
    <Modal
      open={open} onClose={onClose} size="lg"
      title={t(line ? "coa.form.editTitle" : "coa.form.addTitle")}
    >
      {open && (
        // Keyed so each opening starts from the line as it is.
        <LineForm
          key={line?.key ?? "new"} line={line} lines={lines} names={names}
          onClose={onClose} onSaved={onSaved}
        />
      )}
    </Modal>
  );
}

function LineForm({
  line, lines, names, onClose, onSaved,
}: {
  line: StoreBookLineRow | null;
  lines: StoreBookLineRow[];
  names: Map<string, string>;
  onClose: () => void;
  onSaved: (next: StoreBookAccounts, name: string) => void;
}) {
  const t = useT();
  const { data: types } = useDepartmentTypes();
  const [name, setName] = useState(line?.name ?? "");
  const [code, setCode] = useState(line?.code ?? "");
  const [column, setColumn] = useState<StoreBookLineColumn>(line?.column ?? "sales");
  const [category, setCategory] = useState<StoreBookLineCategory>(
    line?.category ?? "revenue",
  );
  // A new line's category follows its column until somebody picks one.
  const [categoryPicked, setCategoryPicked] = useState(line != null);
  const [inTotal, setInTotal] = useState(line?.in_total ?? true);
  const [source, setSource] = useState<StoreBookLineSource>(line?.source ?? "entry");
  const [formula, setFormula] = useState(line?.formula ?? "");
  const [caret, setCaret] = useState<number | null>(null);
  const [carryFrom, setCarryFrom] = useState(line?.carry_from ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Figures and departments only move with a line that holds none.
  const locked = line != null && line.in_use;
  const others = lines.filter((l) => l.key !== line?.key && l.code);
  const carryable = others.filter((l) => l.source === "entry");
  const nameOf = (l: StoreBookLineRow) => names.get(l.key) ?? l.name;
  const shownCode = code.trim() || (name.trim() ? codeFromName(name) : "");

  function insert(text: string) {
    const at = caret ?? formula.length;
    const before = formula.slice(0, at);
    const after = formula.slice(at);
    const pad = (s: string) => (s && !/\s$/.test(s) ? `${s} ` : s);
    const next = `${pad(before)}${text}${after && !/^\s/.test(after) ? " " : ""}${after}`;
    setFormula(next.slice(0, FORMULA_MAX));
    setCaret(pad(before).length + text.length);
    setError(null);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const clean = name.trim();
    if (!clean || busy) return;
    setBusy(true);
    setError(null);
    const account = {
      code: code.trim() || undefined,
      category,
      in_total: column === "hidden" ? true : inTotal,
      source,
      formula: source === "formula" ? formula.trim() : undefined,
      carry_from: source === "carry" ? carryFrom : undefined,
    };
    try {
      const next = line
        ? await updateStoreBookLine(line.key, {
          ...account,
          name: clean === line.name ? undefined : clean,
          code: account.code === line.code ? undefined : account.code,
          column: column === line.column ? undefined : column,
          source,
          formula: source === "formula" ? formula.trim() : undefined,
          carry_from: source === "carry" ? carryFrom : undefined,
        })
        : await addStoreBookLine({ name: clean, column, ...account });
      onSaved(next, clean);
    } catch (err) {
      setError(apiErrorMessage(err, t("coa.lines.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const ready = name.trim() !== ""
    && (source !== "formula" || formula.trim() !== "")
    && (source !== "carry" || carryFrom !== "");

  return (
    <form onSubmit={onSubmit} className={styles.lineForm}>
      <div className={styles.formGrid}>
        <Field label={t("coa.lines.name")} required>
          <Input
            value={name} maxLength={NAME_MAX} required autoFocus
            placeholder={t("coa.lines.namePlaceholder")}
            onChange={(e) => { setName(e.target.value); setError(null); }}
          />
        </Field>
        <Field
          label={t("coa.lines.column")}
          hint={locked ? t("coa.form.columnLocked") : undefined}
        >
          <Select
            value={column} disabled={locked}
            onChange={(e) => {
              const next = e.target.value as StoreBookLineColumn;
              setColumn(next);
              if (!categoryPicked) setCategory(COLUMN_CATEGORY[next]);
            }}
          >
            {LINE_COLUMNS.map((c) => (
              <option key={c.key} value={c.key}>{t(c.label)}</option>
            ))}
          </Select>
        </Field>
      </div>

      {column === "hidden" && (
        <p className={styles.hint}>{t("coa.form.hiddenHint")}</p>
      )}

      {/* A name and a column make a line. The rest is for the
          accountant or a worked-out line, so it is folded away, open
          on a line that uses it. */}
      <Disclosure
        summary={t("dept.moreSettings")}
        defaultOpen={line != null && (line.source !== "entry"
          || (!line.in_total && line.column !== "hidden"))}
      >
      <div className={styles.lineForm}>
      <div className={styles.formGrid}>
        <Field label={t("coa.form.category")} hint={t("coa.form.categoryHint")}>
          <Select
            value={category}
            onChange={(e) => {
              setCategory(e.target.value as StoreBookLineCategory);
              setCategoryPicked(true);
            }}
          >
            {LINE_CATEGORIES.map((c) => (
              <option key={c.key} value={c.key}>{t(c.label)}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("coa.form.code")} hint={t("coa.form.codeHint")}>
          <Input
            className="ds-mono"
            value={code} maxLength={CODE_MAX}
            placeholder={shownCode}
            onChange={(e) => {
              setCode(e.target.value.toUpperCase().replace(/\s+/g, "_"));
              setError(null);
            }}
          />
        </Field>
      </div>

      {column !== "hidden" && (
        // Days already closed hold money on it: their totals stay.
        <Checkbox checked={inTotal} onChange={setInTotal} disabled={locked}>
          {t("coa.form.inTotal")}
        </Checkbox>
      )}

      <Field
        label={t("coa.form.source")}
        hint={line?.type_key || locked ? t("coa.form.sourceLocked") : undefined}
      >
        <Select
          value={source}
          disabled={line != null && line.source === "entry"
            && (locked || line.type_key != null)}
          onChange={(e) => { setSource(e.target.value as StoreBookLineSource); setError(null); }}
        >
          {LINE_SOURCES.map((s) => (
            <option key={s.key} value={s.key}>{t(s.label)}</option>
          ))}
        </Select>
      </Field>

      {source === "formula" && (
        <div className={styles.builder}>
          <Field label={t("coa.form.formula")} hint={t("coa.form.formulaHint")} tip={t("coa.form.formulaTip")} required>
            <Textarea
              className="ds-mono"
              rows={3} value={formula} maxLength={FORMULA_MAX}
              placeholder={t("coa.form.formulaPlaceholder")}
              onChange={(e) => {
                setFormula(e.target.value);
                setCaret(e.target.selectionStart);
                setError(null);
              }}
              onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
            />
          </Field>
          <div className={styles.insertRow} role="group" aria-label={t("coa.form.operators")}>
            {OPERATORS.map((op) => (
              <Button
                key={op} size="sm" tone="secondary"
                aria-label={t("coa.form.insert", { what: op })}
                onClick={() => insert(op)}
              >
                {op}
              </Button>
            ))}
          </div>
          <div className={styles.insertGrid}>
            <Field label={t("coa.form.insertLine")}>
              <Select
                value=""
                onChange={(e) => { if (e.target.value) insert(e.target.value); }}
              >
                <option value="">{t("coa.form.pick")}</option>
                {others.map((l) => (
                  <option key={l.key} value={l.code}>
                    {`${nameOf(l)} — ${l.code}`}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("coa.form.insertSetting")}>
              <Select
                value=""
                onChange={(e) => { if (e.target.value) insert(e.target.value); }}
              >
                <option value="">{t("coa.form.pick")}</option>
                <option value="SUM_SECTION(IN)">{t("coa.form.sumIn")}</option>
                <option value="SUM_SECTION(OUT)">{t("coa.form.sumOut")}</option>
                <option value="SUM_SECTION(DEPOSIT)">{t("coa.form.sumDeposit")}</option>
                <option value="SALES_TAX_RATE">{t("coa.form.taxRate")}</option>
                {(types?.types ?? []).map((ty) => (
                  <option key={ty.key} value={`COMMISSION(${ty.key})`}>
                    {t("coa.form.commission", { type: typeName(ty.key, types?.types) })}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
        </div>
      )}

      {source === "carry" && (
        <Field label={t("coa.form.carryFrom")} tip={t("coa.form.carryHint")} required>
          <Select value={carryFrom} onChange={(e) => { setCarryFrom(e.target.value); setError(null); }}>
            <option value="">{t("coa.form.pick")}</option>
            {carryable.map((l) => (
              <option key={l.key} value={l.code}>{`${nameOf(l)} — ${l.code}`}</option>
            ))}
          </Select>
        </Field>
      )}

      </div>
      </Disclosure>

      {error && <Alert tone="error">{error}</Alert>}

      <ModalActions>
        <Button tone="secondary" onClick={onClose} disabled={busy}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy || !ready}>
          {t(line ? "common.saveChanges" : "coa.lines.add")}
        </Button>
      </ModalActions>
    </form>
  );
}

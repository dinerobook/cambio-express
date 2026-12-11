import { useState, type FormEvent } from "react";

import {
  addStoreBookLine, deleteStoreBookLine, updateStoreBookLine, type StoreBookAccounts, type StoreBookLineColumn,
  type StoreBookLineRow,
} from "../api/storebook";
import { apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import {
  Alert, Button, Card, ConfirmDialog, Field, Input, Modal, ModalActions,
  Pill, RowActions, Section, Select, Switch, useToast,
} from "./ui";
import { useT, type MessageKey } from "../i18n";
import { useDepartmentTypes } from "../api/dayclose";
import { typeName } from "../lib/departmentTypes";
import styles from "./StoreBookLinesSetup.module.css";

// The Chart of accounts page's Lines tab: the store's own daily book.
//
// The owner (2026-11-28): every store has its own daily book fields —
// two of their stores, in the back office they use today, show
// different sets. So a store adds lines (a name and a column), switches
// off the ones it does not use, renames or deletes its own. The
// built-in lines are only what the register's day close fills, plus
// Opening balance and Closing cash, which are always on; a line marked
// "For <type>" was made by the first department of that type. The
// rules live on the server (`api/Modules/StoreBook/Services/lines.py`):
// the register leaves a line that is off empty, an off line comes back
// on a day that holds money on it, and only an unused line of the
// store's own can be deleted.
//
// Every change is saved at once (a switch is a setting) and the
// server answers with the whole page, handed to `onChange`.

const NAME_MAX = 40;

// Every column, also Deposit & balance, which has no built-in line and
// leaves the day page's layout until the store adds a line to it.
const COLUMNS: { key: StoreBookLineColumn; label: MessageKey }[] = [
  { key: "sales", label: "sb.col.sales" },
  { key: "tenders", label: "sb.col.tenders" },
  { key: "deposit", label: "sb.col.deposit" },
];

export default function StoreBookLinesSetup({
  data, names, onChange,
}: {
  data: StoreBookAccounts;
  /** Every line's name as a person reads it (lineNaming). */
  names: Map<string, string>;
  onChange: (next: StoreBookAccounts) => void;
}) {
  const t = useT();
  const toast = useToast();
  const showError = useApiErrorToast();

  const { data: types } = useDepartmentTypes();
  const columns = COLUMNS.map((c) => ({ key: c.key, label: t(c.label) }));

  const [name, setName] = useState("");
  const [column, setColumn] = useState<StoreBookLineColumn>("sales");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<StoreBookLineRow | null>(null);
  const [deleting, setDeleting] = useState<StoreBookLineRow | null>(null);

  const nameOf = (line: StoreBookLineRow) => names.get(line.key) ?? line.name;

  async function onAdd(e: FormEvent) {
    e.preventDefault();
    const clean = name.trim();
    if (!clean || adding) return;
    setAdding(true);
    setAddError(null);
    try {
      onChange(await addStoreBookLine(clean, column));
      setName("");
      toast({ message: t("coa.lines.added", { name: clean }), tone: "success" });
    } catch (err) {
      setAddError(apiErrorMessage(err, t("coa.lines.addFailed")));
    } finally {
      setAdding(false);
    }
  }

  async function onShown(line: StoreBookLineRow, shown: boolean) {
    setBusyKey(line.key);
    try {
      onChange(await updateStoreBookLine(line.key, { hidden: !shown }));
      toast({
        message: t(shown ? "coa.lines.shownToast" : "coa.lines.hiddenToast", {
          name: nameOf(line),
        }),
        tone: "success",
      });
    } catch (err) {
      showError(err, t("coa.lines.saveFailed"));
    } finally {
      setBusyKey(null);
    }
  }

  return (
    <>
      <Section title={t("coa.lines.addTitle")}>
        <Card>
          <form onSubmit={onAdd} className={styles.addForm}>
            <Field label={t("coa.lines.name")} required>
              <Input
                value={name} maxLength={NAME_MAX} required
                placeholder={t("coa.lines.namePlaceholder")}
                onChange={(e) => { setName(e.target.value); setAddError(null); }}
              />
            </Field>
            <Field label={t("coa.lines.column")}>
              <Select
                value={column}
                onChange={(e) => setColumn(e.target.value as StoreBookLineColumn)}
              >
                {columns.map((c) => (
                  <option key={c.key} value={c.key}>{c.label}</option>
                ))}
              </Select>
            </Field>
            <div className={styles.addButton}>
              <Button type="submit" busy={adding} disabled={adding || !name.trim()}>
                {t("coa.lines.add")}
              </Button>
            </div>
          </form>
          <p className={styles.hint}>{t("coa.lines.addHint")}</p>
          {addError && <Alert tone="error">{addError}</Alert>}
        </Card>
      </Section>

      <Section title={t("coa.lines.title")}>
        <p className={styles.intro}>{t("coa.lines.hint")}</p>
        <div className={styles.columns}>
          {columns.map((c) => {
            const lines = data.lines.filter((l) => l.column === c.key);
            const shown = lines.filter((l) => !l.hidden).length;
            return (
              <Card key={c.key} padding="0">
                <div className={styles.columnHead}>
                  <h3 className={styles.columnTitle}>{c.label}</h3>
                  <span className={styles.columnCount}>
                    {t("coa.lines.count", { shown, total: lines.length })}
                  </span>
                </div>
                {lines.length === 0 && (
                  <p className={styles.empty}>{t("coa.lines.empty")}</p>
                )}
                <ul className={styles.rows}>
                  {lines.map((line) => (
                    <li
                      key={line.key} className={styles.row}
                      data-hidden={line.hidden || undefined}
                    >
                      <div className={styles.lineName}>
                        <span className={styles.name}>{nameOf(line)}</span>
                        <span className={styles.tags}>
                          {line.custom && !line.type_key && (
                            <Pill tone="accent">{t("coa.lines.yours")}</Pill>
                          )}
                          {line.type_key && (
                            <Pill tone="accent">
                              {t(
                                line.type_payout
                                  ? "coa.lines.forTypePayout" : "coa.lines.forType",
                                { type: typeName(line.type_key, types?.types) },
                              )}
                            </Pill>
                          )}
                          {line.always_on && (
                            <Pill tone="neutral">{t("coa.lines.alwaysOn")}</Pill>
                          )}
                          {!line.in_total && (
                            <Pill tone="neutral">{t("coa.lines.notInTotal")}</Pill>
                          )}
                          {line.hidden && (
                            <Pill tone="neutral">{t("coa.lines.hidden")}</Pill>
                          )}
                        </span>
                      </div>
                      <div className={styles.controls}>
                        {!line.always_on && (
                          <Switch
                            checked={!line.hidden}
                            disabled={busyKey === line.key}
                            aria-label={t("coa.lines.showOf", { name: nameOf(line) })}
                            onChange={(next) => { void onShown(line, next); }}
                          />
                        )}
                        {line.custom && (
                          <RowActions
                            title={nameOf(line)}
                            actions={[
                              {
                                label: t("coa.lines.rename"),
                                onClick: () => setRenaming(line),
                              },
                              {
                                label: t("coa.lines.delete"),
                                tone: "danger",
                                // In use: money, a register figure or a
                                // department on it. Hide it instead.
                                hidden: line.in_use,
                                onClick: () => setDeleting(line),
                              },
                            ]}
                          />
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </Card>
            );
          })}
        </div>
      </Section>

      <RenameModal
        line={renaming}
        onClose={() => setRenaming(null)}
        onSaved={(next) => {
          onChange(next);
          setRenaming(null);
          toast({ message: t("coa.lines.renamed"), tone: "success" });
        }}
      />
      <DeleteDialog
        line={deleting}
        name={deleting ? nameOf(deleting) : ""}
        onClose={() => setDeleting(null)}
        onDeleted={(next) => {
          onChange(next);
          setDeleting(null);
          toast({ message: t("coa.lines.deleted"), tone: "success" });
        }}
      />
    </>
  );
}

function RenameModal({
  line, onClose, onSaved,
}: {
  line: StoreBookLineRow | null;
  onClose: () => void;
  onSaved: (next: StoreBookAccounts) => void;
}) {
  const t = useT();
  return (
    <Modal open={line != null} onClose={onClose} title={t("coa.lines.renameTitle")}>
      {line && (
        // Keyed so each opening starts from the line's own name.
        <RenameForm key={line.key} line={line} onClose={onClose} onSaved={onSaved} />
      )}
    </Modal>
  );
}

function RenameForm({
  line, onClose, onSaved,
}: {
  line: StoreBookLineRow;
  onClose: () => void;
  onSaved: (next: StoreBookAccounts) => void;
}) {
  const t = useT();
  const [value, setValue] = useState(line.name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const clean = value.trim();
    if (!clean || busy) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await updateStoreBookLine(line.key, { name: clean }));
    } catch (err) {
      setError(apiErrorMessage(err, t("coa.lines.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className={styles.renameForm}>
      <Field label={t("coa.lines.name")} required error={error ?? undefined}>
        <Input
          value={value} maxLength={NAME_MAX} required autoFocus
          onChange={(e) => { setValue(e.target.value); setError(null); }}
        />
      </Field>
      <ModalActions>
        <Button tone="secondary" onClick={onClose} disabled={busy}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy || !value.trim()}>
          {t("common.saveChanges")}
        </Button>
      </ModalActions>
    </form>
  );
}

function DeleteDialog({
  line, name, onClose, onDeleted,
}: {
  line: StoreBookLineRow | null;
  name: string;
  onClose: () => void;
  onDeleted: (next: StoreBookAccounts) => void;
}) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onConfirm() {
    if (!line) return;
    setBusy(true);
    setError(null);
    try {
      onDeleted(await deleteStoreBookLine(line.key));
    } catch (err) {
      setError(apiErrorMessage(err, t("coa.lines.deleteFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <ConfirmDialog
      open={line != null}
      title={t("coa.lines.deleteTitle")}
      message={t("coa.lines.deleteMessage", { name })}
      confirmLabel={t("coa.lines.delete")}
      confirmTone="danger"
      busy={busy}
      error={error}
      onConfirm={() => { void onConfirm(); }}
      onCancel={() => { setError(null); onClose(); }}
    />
  );
}

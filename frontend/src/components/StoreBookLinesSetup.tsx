import { useState } from "react";

import {
  deleteStoreBookLine, updateStoreBookLine, type StoreBookAccounts,
  type StoreBookLineRow,
} from "../api/storebook";
import { apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import {
  Button, ConfirmDialog, DataTable, Pill, RowActions, Section, Switch, useToast,
  type DataColumn,
} from "./ui";
import { useT } from "../i18n";
import { useDepartmentTypes } from "../api/dayclose";
import { typeName } from "../lib/departmentTypes";
import StoreBookLineForm from "./StoreBookLineForm";
import { LINE_COLUMNS } from "../lib/storeBookLines";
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
// store's own can be deleted (a used one says so: switch it off).
//
// Every line is an account (phase 3, owner 2026-12-10): its code (the
// name a formula uses), category, whether it counts in its column, and
// where its figure comes from. Hidden (P&L only) is a fourth column,
// on no column of the cash count. Add and a click on the store's own
// line open one form (`StoreBookLineForm`); a column is a kit
// `<DataTable>` (UI-STANDARDS §7: a row opens one way, the row's menu
// holds only the other jobs).
//
// Every change is saved at once (a switch is a setting) and the
// server answers with the whole page, handed to `onChange`.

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
  // Every column, also Deposit & balance and Hidden, which have no
  // built-in line.
  const columns = LINE_COLUMNS.map((c) => ({ key: c.key, label: t(c.label) }));

  const [busyKey, setBusyKey] = useState<string | null>(null);
  // null: closed; "new": adding; a line: changing it.
  const [editing, setEditing] = useState<StoreBookLineRow | "new" | null>(null);
  const [deleting, setDeleting] = useState<StoreBookLineRow | null>(null);

  const nameOf = (line: StoreBookLineRow) => names.get(line.key) ?? line.name;
  // A line of the store's own that something uses cannot be deleted:
  // money, a register figure or a department on it, or another line's
  // formula naming it.
  const inUse = (line: StoreBookLineRow) => line.in_use || line.used_by != null;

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

  const tableColumns: DataColumn<StoreBookLineRow>[] = [
    {
      key: "line", header: t("coa.lines.col.line"), label: t("coa.lines.col.line"),
      render: (line) => (
        <div className={styles.lineName}>
          <span className={styles.name}>{nameOf(line)}</span>
          <code className={`ds-mono ${styles.code}`}>{line.code}</code>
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
            {line.source === "formula" && (
              <span title={line.formula ?? undefined}>
                <Pill tone="info">{t("coa.lines.formula")}</Pill>
              </span>
            )}
            {line.source === "carry" && (
              <Pill tone="info">
                {t("coa.lines.carried", { code: line.carry_from ?? "" })}
              </Pill>
            )}
            {line.always_on && (
              <Pill tone="neutral">{t("coa.lines.alwaysOn")}</Pill>
            )}
            {!line.in_total && line.column !== "hidden" && (
              <Pill tone="neutral">{t("coa.lines.notInTotal")}</Pill>
            )}
            {line.hidden && (
              <Pill tone="neutral">{t("coa.lines.hidden")}</Pill>
            )}
          </span>
          {/* Where Delete would be, the reason it is not. */}
          {line.custom && inUse(line) && (
            <span className={styles.inUse}>{t("coa.lines.inUse")}</span>
          )}
        </div>
      ),
    },
    {
      key: "on", header: t("coa.lines.col.on"), label: t("coa.lines.col.on"),
      render: (line) => (line.always_on ? null : (
        <Switch
          checked={!line.hidden}
          disabled={busyKey === line.key}
          aria-label={t("coa.lines.showOf", { name: nameOf(line) })}
          onChange={(next) => { void onShown(line, next); }}
        />
      )),
    },
    {
      // Blank header: the row's other jobs (UI-STANDARDS §7).
      key: "actions", header: "", label: "", align: "right",
      render: (line) => (line.custom && !inUse(line) ? (
        <RowActions
          title={nameOf(line)}
          actions={[
            {
              label: t("coa.lines.delete"),
              tone: "danger",
              onClick: () => setDeleting(line),
            },
          ]}
        />
      ) : null),
    },
  ];

  return (
    <>
      <Section
        title={t("coa.lines.title")}
        actions={
          <Button size="sm" onClick={() => setEditing("new")}>
            {t("coa.lines.add")}
          </Button>
        }
      >
        <p className={styles.intro}>{t("coa.lines.hint")}</p>
        <p className={styles.intro}>{t("coa.lines.addHint")}</p>
        <div className={styles.columns}>
          {columns.map((c) => {
            const lines = data.lines.filter((l) => l.column === c.key);
            const shown = lines.filter((l) => !l.hidden).length;
            return (
              <div key={c.key} className={styles.column}>
                <div className={styles.columnHead}>
                  <h3 className={styles.columnTitle}>{c.label}</h3>
                  <span className={styles.columnCount}>
                    {t("coa.lines.count", { shown, total: lines.length })}
                  </span>
                </div>
                <DataTable
                  columns={tableColumns}
                  rows={lines}
                  rowKey={(line) => line.key}
                  // Only the store's own line has a form; a built-in
                  // one is switched on or off, nothing more.
                  onRowClick={(line) => setEditing(line)}
                  rowOpens={(line) => line.custom}
                  rowLabel={(line) => t("common.openNamed", { name: nameOf(line) })}
                  rowClassName={(line) => (line.hidden ? styles.hiddenRow : undefined)}
                  emptyTitle={t("coa.lines.empty")}
                />
              </div>
            );
          })}
        </div>
      </Section>

      <StoreBookLineForm
        open={editing != null}
        line={editing === "new" ? null : editing}
        lines={data.lines}
        names={names}
        onClose={() => setEditing(null)}
        onSaved={(next, name) => {
          const added = editing === "new";
          onChange(next);
          setEditing(null);
          toast({
            message: added
              ? t("coa.lines.added", { name }) : t("coa.lines.saved", { name }),
            tone: "success",
          });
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

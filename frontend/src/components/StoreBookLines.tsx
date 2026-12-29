import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  addStoreBookLine, deleteStoreBookLine, storeBookLabel, updateStoreBookLine,
  useStoreBookLines, type StarterLineRow, type StoreBookLineCategory,
  type StoreBookLines as Lines, type StoreBookSheetLine,
} from "../api/storebook";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { STARTER_LEVELS } from "../lib/storeBookLines";
import {
  Alert, Button, Checkbox, ConfirmDialog, ErrorState, Field, Input, Loading,
  Modal, ModalActions, RowActions, Switch, useToast,
} from "./ui";
import { tIfKey, useT, type MessageKey } from "../i18n";
import styles from "./StoreBookLines.module.css";

// The Daily book's own lines, changed where they are seen: "Add line"
// and "Edit lines" at the foot of the In and of the Out card (owner,
// 2026-12-24: the Lines tab on the Chart of accounts had no job a
// person could name). The column is the card that was pressed, so
// adding a line asks its name and one question: is this money the
// store earned (In), or a store expense (Out)? That is what the Retail
// P&L reads. The superadmin's ready-made lines the store does not have
// are offered under the name; a press fills the form in.
//
// "Edit lines" lists the card's lines with a switch: a store hides
// what it does not use, and renames or deletes its own. The rules are
// the server's (`api/Modules/StoreBook/Services/lines.py`).

type Side = "sales" | "tenders";

const NAME_MAX = 40;
const PERM = "chart_of_accounts.update";
const DELETE_PERM = "chart_of_accounts.delete";

// Counting the safe with the drawer already holds this money.
const LINE_HINT: Record<string, MessageKey> = {
  safe_drop: "sbLines.hintSafe",
  safe_loan: "sbLines.hintSafe",
};

/** The Retail P&L counts it: earned money on In, a cost on Out. */
function counts(side: Side, category: StoreBookLineCategory): boolean {
  return side === "sales"
    ? category === "revenue" : category === "expense" || category === "cogs";
}

function categoryOf(side: Side, counted: boolean): StoreBookLineCategory {
  if (side === "sales") return counted ? "revenue" : "liability";
  return counted ? "expense" : "tender";
}

const sameName = (a: string, b: string) =>
  a.trim().replace(/\s+/g, " ").toLowerCase() === b.trim().toLowerCase();

const nameOf = (line: StoreBookSheetLine) => storeBookLabel(line.key, line.name);

export default function StoreBookLines({ side }: { side: Side }) {
  const t = useT();
  const [open, setOpen] = useState<"add" | "edit" | null>(null);
  if (!canDo(PERM)) return null;
  return (
    <div className={styles.foot}>
      <Button size="sm" tone="secondary" onClick={() => setOpen("add")}>
        {t("sbLines.add")}
      </Button>
      <Button size="sm" tone="ghost" onClick={() => setOpen("edit")}>
        {t("sbLines.edit")}
      </Button>
      {open && (
        <LinesPopup side={side} adding={open === "add"} onClose={() => setOpen(null)} />
      )}
    </div>
  );
}

function LinesPopup({
  side, adding, onClose,
}: {
  side: Side;
  adding: boolean;
  onClose: () => void;
}) {
  const t = useT();
  const { data, isError, error, refetch } = useStoreBookLines();
  const refresh = useRefresh();
  const column = t(side === "sales" ? "sb.col.sales" : "sb.col.tenders");
  // The line whose name is being changed takes the popup over.
  const [renaming, setRenaming] = useState<StoreBookSheetLine | null>(null);
  const [busy, setBusy] = useState(false);
  const form = adding || renaming != null;

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={renaming
        ? t("sbLines.renameTitle") : t(adding ? "sbLines.addTitle" : "sbLines.editTitle", { column })}
    >
      {isError && (
        <ErrorState
          message={apiErrorMessage(error, t("sbLines.loadFailed"))}
          onRetry={() => { void refetch(); }}
        />
      )}
      {!data && !isError && <Loading />}
      {data && form && (
        <LineForm
          side={side} data={data} line={renaming}
          busy={busy} setBusy={setBusy}
          onCancel={renaming ? () => setRenaming(null) : onClose}
          onSaved={(next) => {
            refresh(next);
            if (renaming) setRenaming(null);
            else onClose();
          }}
        />
      )}
      {data && !form && (
        <LineList
          side={side} data={data} busy={busy} setBusy={setBusy}
          onRename={setRenaming} onChange={refresh} onClose={onClose}
        />
      )}
    </Modal>
  );
}

/** The new lines on the page behind, and every figure made of them. */
function useRefresh() {
  const qc = useQueryClient();
  return (next: Lines) => {
    qc.setQueriesData({ queryKey: ["storebook", "lines"] }, next);
    for (const key of ["day", "month", "accounts"]) {
      void qc.invalidateQueries({ queryKey: ["storebook", key] });
    }
    void qc.invalidateQueries({ queryKey: ["retail-pl"] });
  };
}

function LineForm({
  side, data, line, busy, setBusy, onCancel, onSaved,
}: {
  side: Side;
  data: Lines;
  /** The line to change; null adds one. */
  line: StoreBookSheetLine | null;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onCancel: () => void;
  onSaved: (next: Lines) => void;
}) {
  const t = useT();
  const toast = useToast();
  const [name, setName] = useState(line?.name ?? "");
  // Most lines on In are sales; most on Out are not an expense.
  const [counted, setCounted] = useState(
    line ? counts(side, line.category) : side === "sales");
  const [error, setError] = useState<string | null>(null);

  const ready = line ? [] : data.ready.filter((r) => r.column === side);
  const picked = ready.find((r) => sameName(name, r.name));
  // A line worked out from others, or fed by a type's departments,
  // keeps what it is.
  const asks = line == null || (line.source === "entry" && !line.type_key);

  function pick(row: StarterLineRow) {
    setName(row.name);
    setCounted(counts(side, row.category));
    setError(null);
  }

  function save(): Promise<Lines> {
    const category = categoryOf(side, counted);
    if (line) {
      return updateStoreBookLine(line.key, {
        name: name.trim(),
        ...(asks && counts(side, line.category) !== counted ? { category } : {}),
      });
    }
    // One the store switched off comes back instead of a second one.
    const off = data.lines.find((l) => l.custom && l.hidden
      && l.column === side && sameName(name, l.name));
    if (off) return updateStoreBookLine(off.key, { hidden: false });
    return addStoreBookLine({
      name: name.trim(), column: side,
      category: picked && counts(side, picked.category) === counted
        ? picked.category : category,
      in_total: true, source: "entry",
    });
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy || !name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await save());
      toast({
        message: t(line ? "sbLines.saved" : "sbLines.added", { name: name.trim() }),
        tone: "success",
      });
    } catch (err) {
      setError(apiErrorMessage(err, t("sbLines.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form">
      {error && <Alert tone="error">{error}</Alert>}
      <Field label={t("sbLines.name")} required hint={picked?.note || undefined}>
        <Input
          value={name} maxLength={NAME_MAX} required autoFocus
          onChange={(e) => setName(e.target.value)}
        />
      </Field>
      {ready.length > 0 && (
        <div className={styles.ready}>
          <p className={styles.readyTitle}>{t("sbLines.ready")}</p>
          {STARTER_LEVELS.map((level) => {
            const rows = ready.filter((r) => r.level === level.key);
            return rows.length === 0 ? null : (
              <div key={level.key} role="group" aria-label={t(level.label)}>
                <p className={styles.level}>{t(level.label)}</p>
                <div className={styles.names}>
                  {rows.map((r) => (
                    <Button
                      key={r.id} size="sm" tone="secondary"
                      aria-pressed={r === picked}
                      onClick={() => pick(r)}
                    >
                      {r.name}
                    </Button>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {asks && (
        <Checkbox checked={counted} onChange={setCounted}>
          {t(side === "sales" ? "sbLines.isSales" : "sbLines.isExpense")}
        </Checkbox>
      )}
      <ModalActions>
        <Button type="button" tone="secondary" onClick={onCancel} disabled={busy}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy || !name.trim()}>
          {t(line ? "common.save" : "sbLines.addSubmit")}
        </Button>
      </ModalActions>
    </form>
  );
}

type Asking = { what: "off" | "delete"; line: StoreBookSheetLine };

function LineList({
  side, data, busy, setBusy, onRename, onChange, onClose,
}: {
  side: Side;
  data: Lines;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onRename: (line: StoreBookSheetLine) => void;
  onChange: (next: Lines) => void;
  onClose: () => void;
}) {
  const t = useT();
  const toast = useToast();
  // A line the register fills is asked before it goes off.
  const [asking, setAsking] = useState<Asking | null>(null);
  const [error, setError] = useState<string | null>(null);

  // A line on neither card (an old Deposit & balance or P&L-only one)
  // is listed with Out, or nothing could change it.
  const lines = data.lines.filter((l) => l.column === side
    || (side === "tenders" && l.column !== "sales"));
  const sections = [...new Set(lines.map((l) => l.section))];

  async function run(call: () => Promise<Lines>, message: string) {
    setBusy(true);
    setError(null);
    try {
      onChange(await call());
      toast({ message, tone: "success" });
      setAsking(null);
    } catch (err) {
      setAsking(null);
      setError(apiErrorMessage(err, t("sbLines.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  function show(line: StoreBookSheetLine, on: boolean) {
    void run(
      () => updateStoreBookLine(line.key, { hidden: !on }),
      t(on ? "sbLines.onToast" : "sbLines.offToast", { name: nameOf(line) }),
    );
  }

  const asked = asking?.line;
  const name = asked ? nameOf(asked) : "";
  return (
    <>
      {error && <Alert tone="error">{error}</Alert>}
      <p className={styles.intro}>{t("sbLines.intro")}</p>
      {sections.map((section) => (
        <section key={section} className={styles.section}>
          {/* "Loyalty rewards" over its one line of that name says it twice. */}
          {!(lines.filter((l) => l.section === section).length === 1
            && nameOf(lines.find((l) => l.section === section)!) === tIfKey(`sb.${section}`)) && (
            <h3 className={styles.sectionTitle}>{tIfKey(`sb.${section}`)}</h3>
          )}
          <ul className={styles.lines}>
            {lines.filter((l) => l.section === section).map((line) => (
              <li key={line.key} className={styles.line}>
                <span className={styles.lineText}>
                  <span className={styles.name}>{nameOf(line)}</span>
                  {LINE_HINT[line.key] && (
                    <span className={styles.note}>{t(LINE_HINT[line.key])}</span>
                  )}
                </span>
                {line.custom && (
                  <RowActions
                    title={nameOf(line)}
                    actions={[
                      { label: t("sbLines.rename"), onClick: () => onRename(line) },
                      // One with money, a department or a formula on it
                      // can only be switched off.
                      ...(line.in_use || line.used_by != null ? [] : [{
                        label: t("common.delete"), tone: "danger" as const,
                        perm: DELETE_PERM,
                        onClick: () => setAsking({ what: "delete", line }),
                      }]),
                    ]}
                  />
                )}
                {line.always_on
                  ? <span className={styles.note}>{t("sbLines.alwaysOn")}</span>
                  : (
                    <Switch
                      checked={!line.hidden}
                      disabled={busy}
                      aria-label={t("sbLines.showOf", { name: nameOf(line) })}
                      onChange={(on) => {
                        if (!on && (line.departments.length > 0 || line.register_fills)) {
                          setAsking({ what: "off", line });
                        } else show(line, on);
                      }}
                    />
                  )}
              </li>
            ))}
          </ul>
        </section>
      ))}
      <ModalActions>
        <Button onClick={onClose} disabled={busy}>{t("common.close")}</Button>
      </ModalActions>

      <ConfirmDialog
        open={asking?.what === "off"}
        title={t("sbLines.offTitle", { name })}
        message={asked?.departments.length
          ? t("sbLines.offDepartments", { names: asked.departments.join(", ") })
          : t("sbLines.offRegister")}
        confirmLabel={t("sbLines.offButton")}
        busy={busy}
        onConfirm={() => { if (asked) show(asked, false); }}
        onCancel={() => setAsking(null)}
      />
      <ConfirmDialog
        open={asking?.what === "delete"}
        title={t("sbLines.deleteTitle", { name })}
        message={t("sbLines.deleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => {
          if (asked) void run(() => deleteStoreBookLine(asked.key), t("sbLines.deleted", { name }));
        }}
        onCancel={() => setAsking(null)}
      />
    </>
  );
}

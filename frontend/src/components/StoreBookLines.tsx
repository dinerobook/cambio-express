import { useId, useRef, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  addStoreBookLine, deleteStoreBookLine, storeBookLabel, updateStoreBookLine,
  useStoreBookLines, type StarterLineRow, type StoreBookLineCategory,
  type StoreBookLines as Lines, type StoreBookSheetLine,
} from "../api/storebook";
import { apiErrorMessage } from "../lib/api";
import { showFirstError } from "../lib/showFirstError";
import { STARTER_LEVELS } from "../lib/storeBookLines";
import {
  Alert, Button, Card, Checkbox, ConfirmDialog, ErrorState, Field, Input,
  Loading, Modal, ModalActions, RowActions, SegmentedControl, Switch, useToast,
} from "./ui";
import { useT, type MessageKey } from "../i18n";
import styles from "./StoreBookLines.module.css";

// The Chart of accounts page's Custom fields tab: the fields a store
// adds to its Daily book, one card for In and one for Out (owner,
// 2026-12-29; they were changed at the foot of the Daily book's cards
// before, and the book is now only for amounts). The code's word for a
// field is a line (`StoreBookLine`), the screen's is field.
//
// "Add field" asks where it goes, its name, and one question: is this
// money the store earned (In), or a store expense (Out)? That is what
// the Retail P&L reads. The superadmin's ready-made ones the store does
// not have are offered under the name; a press fills the form in.
//
// "Edit fields" lists one card's fields: the store renames or deletes
// its own, and a built-in one it does not use has a switch (owner,
// 2026-12-30: no switch on a field the store added). A deleted one that
// has money on its old days comes in the answer as `hidden`: no list
// shows it, and "Add field" with its name brings it back. The rules are
// the server's (`api/Modules/StoreBook/Services/lines.py`). The whole
// tab asks `custom_fields.update`, off for every store until the
// platform turns it on; Delete asks its own box.

type Side = "sales" | "tenders";

const SIDES: Side[] = ["sales", "tenders"];
const TITLE: Record<Side, MessageKey> = {
  sales: "sb.col.sales", tenders: "sb.col.tenders",
};
const ABOUT: Record<Side, MessageKey> = {
  sales: "sbLines.inAbout", tenders: "sbLines.outAbout",
};

const NAME_MAX = 40;
const DELETE_PERM = "custom_fields.delete";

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

const isDeleted = (line: StoreBookSheetLine) => line.custom && line.hidden;

/** One card's fields. One on neither card (an old Deposit & Balance or
 *  P&L-only one) is listed with Out, or nothing could change it. */
const linesOf = (data: Lines, side: Side) => data.lines.filter((l) => !isDeleted(l)
  && (l.column === side || (side === "tenders" && l.column !== "sales")));

/** A person says what it is; one worked out from others, or made for a
 *  department type, keeps what it is. */
const isTyped = (line: StoreBookSheetLine) => line.source === "entry" && !line.type_key;

const PL_NOTE: Partial<Record<StoreBookLineCategory, MessageKey>> = {
  revenue: "sbLines.plSales",
  expense: "sbLines.plExpense",
  cogs: "sbLines.plCost",
};

/** What the Retail P&L does with it, only where the card can say it
 *  truly: a lottery field is not counted whole, but its commission is. */
function plNote(line: StoreBookSheetLine): MessageKey | null {
  const side: Side = line.column === "sales" ? "sales" : "tenders";
  if (!line.in_total || line.source !== "entry") return null;
  if (counts(side, line.category)) return PL_NOTE[line.category] ?? null;
  if (PL_NOTE[line.category] || !isTyped(line) || line.departments.length > 0) return null;
  return "sbLines.plNone";
}

type Popup = { what: "add" } | { what: "edit"; side: Side };

export default function StoreBookLines() {
  const t = useT();
  const { data, isError, error, refetch, isFetching } = useStoreBookLines();
  const [popup, setPopup] = useState<Popup | null>(null);

  if (!data) {
    return isError ? (
      <ErrorState
        message={apiErrorMessage(error, t("sbLines.loadFailed"))}
        onRetry={() => { void refetch(); }}
        busy={isFetching}
      />
    ) : <Loading />;
  }
  return (
    <>
      <div className={styles.top}>
        <p className={styles.about}>{t("sbLines.about")}</p>
        <Button onClick={() => setPopup({ what: "add" })}>{t("sbLines.addButton")}</Button>
      </div>
      <div className={styles.cards}>
        {SIDES.map((side) => (
          <SideCard
            key={side} side={side} data={data}
            onEdit={() => setPopup({ what: "edit", side })}
          />
        ))}
      </div>
      {popup && <LinesPopup popup={popup} data={data} onClose={() => setPopup(null)} />}
    </>
  );
}

function SideCard({
  side, data, onEdit,
}: { side: Side; data: Lines; onEdit: () => void }) {
  const t = useT();
  const titleId = useId();
  const lines = linesOf(data, side);
  const own = lines.filter((l) => l.custom);
  const builtIn = lines.filter((l) => !l.custom && !l.hidden);
  return (
    <Card className={styles.card}>
      <div role="group" aria-labelledby={titleId}>
        <div className={styles.head}>
          <div>
            <h2 id={titleId} className={styles.title}>{t(TITLE[side])}</h2>
            <p className={styles.note}>{t(ABOUT[side])}</p>
          </div>
          <Button
            tone="secondary" onClick={onEdit}
            aria-label={t("sbLines.editTitle", { column: t(TITLE[side]) })}
          >
            {t("sbLines.edit")}
          </Button>
        </div>
        {own.length === 0 ? (
          <div className={styles.none}>
            <p className={styles.name}>{t("sbLines.none")}</p>
            <p className={styles.note}>{t("sbLines.noneHint")}</p>
          </div>
        ) : (
          <ul className={styles.lines}>
            {own.map((line) => {
              const pl = plNote(line);
              const fed = line.departments.length > 0 || line.register_fills;
              const notes = [
                ...(fed ? [t("sbLines.fed")] : []), ...(pl ? [t(pl)] : []),
              ];
              return (
                <li key={line.key} className={styles.line}>
                  <span className={styles.lineText}>
                    <span className={styles.name}>{nameOf(line)}</span>
                    {notes.length > 0 && (
                      <span className={styles.note}>{notes.join(" · ")}</span>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        {builtIn.length > 0 && (
          <p className={styles.also}>
            {t("sbLines.there", { names: builtIn.map(nameOf).join(", ") })}
          </p>
        )}
      </div>
    </Card>
  );
}

function LinesPopup({
  popup, data, onClose,
}: { popup: Popup; data: Lines; onClose: () => void }) {
  const t = useT();
  const refresh = useRefresh();
  // The field whose name is being changed takes the popup over.
  const [renaming, setRenaming] = useState<StoreBookSheetLine | null>(null);
  const [busy, setBusy] = useState(false);

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={popup.what === "add" ? t("sbLines.add")
        : renaming ? t("sbLines.renameTitle")
          : t("sbLines.editTitle", { column: t(TITLE[popup.side]) })}
    >
      {popup.what === "edit" && !renaming ? (
        <LineList
          side={popup.side} data={data} busy={busy} setBusy={setBusy}
          onRename={setRenaming} onChange={refresh} onClose={onClose}
        />
      ) : (
        <LineForm
          data={data} line={renaming} busy={busy} setBusy={setBusy}
          onCancel={renaming ? () => setRenaming(null) : onClose}
          onSaved={(next) => {
            refresh(next);
            if (renaming) setRenaming(null);
            else onClose();
          }}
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
  data, line, busy, setBusy, onCancel, onSaved,
}: {
  data: Lines;
  /** The field to change; null adds one. */
  line: StoreBookSheetLine | null;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onCancel: () => void;
  onSaved: (next: Lines) => void;
}) {
  const t = useT();
  const toast = useToast();
  const [side, setSide] = useState<Side | null>(
    line && (line.column === "sales" ? "sales" : "tenders"));
  const [name, setName] = useState(line?.name ?? "");
  // What the person ticked; until then the box says what is usual.
  const [tick, setTick] = useState<boolean | null>(null);
  // Save was pressed: from then on what is missing is said.
  const [tried, setTried] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sides = useRef<HTMLDivElement>(null);
  const nameBox = useRef<HTMLInputElement>(null);

  const ready = line ? [] : data.ready.filter((r) => r.column === side);
  const picked = ready.find((r) => sameName(name, r.name));
  // One the store deleted comes back instead of a second one: its old
  // days still have its money.
  const gone = line ? undefined : data.lines.find((l) => isDeleted(l)
    && l.column === side && sameName(name, l.name));
  // The field there already: its old days are counted the way its tick
  // says, so the box starts from that and not from what is usual.
  const there = line ?? gone;
  const was = there && side ? counts(side, there.category) : null;
  // Most fields on In are sales; most on Out are not an expense.
  const counted = tick ?? was
    ?? (picked && side ? counts(side, picked.category) : side === "sales");
  const asks = side != null && (there == null || isTyped(there));
  // A built-in field shown on that side has the name, as this person
  // reads it (the server knows the English one).
  const taken = data.lines.find((l) => !l.custom && !l.hidden && l.column === side
    && sameName(name, nameOf(l)) && !(line && sameName(name, line.name)));
  const nameWrong = taken ? t("srv.lineTaken", { name: nameOf(taken) })
    : !name.trim() ? t("sbLines.nameMissing") : undefined;

  function pick(row: StarterLineRow) {
    setName(row.name);
    setTick(null);
    setError(null);
  }

  function save(where: Side): Promise<Lines> {
    const category = categoryOf(where, counted);
    if (there) {
      return updateStoreBookLine(there.key, {
        ...(line ? { name: name.trim() } : { hidden: false }),
        ...(asks && was !== counted ? { category } : {}),
      });
    }
    return addStoreBookLine({
      name: name.trim(), column: where,
      category: picked && counts(where, picked.category) === counted
        ? picked.category : category,
      in_total: true, source: "entry",
    });
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!side || nameWrong) {
      setTried(true);
      if (side) nameBox.current?.focus();
      else sides.current?.querySelector("button")?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const next = await save(side);
      onSaved(next);
      toast({
        message: t(line ? "sbLines.saved" : "sbLines.added", {
          // As the store has it now: every word with a capital.
          name: next.lines.find((l) => l.column === side && !isDeleted(l)
            && sameName(name, l.name))?.name ?? name.trim(),
        }),
        tone: "success",
      });
    } catch (err) {
      setError(apiErrorMessage(err, t("sbLines.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form ds-form--roomy" noValidate>
      {error && <Alert tone="error">{error}</Alert>}
      {!line && (
        <Field
          group label={t("sbLines.where")} required
          error={tried && !side ? t("sbLines.whereMissing") : undefined}
        >
          <SegmentedControl<Side | "">
            ref={sides} fullWidth boxes disabled={busy}
            aria-label={t("sbLines.where")}
            value={side ?? ""}
            onChange={(next) => {
              if (next) setSide(next);
              setTick(null);
              setError(null);
            }}
            options={SIDES.map((s) => ({
              value: s,
              label: (
                <span className={styles.side}>
                  <span className={styles.sideName}>{t(TITLE[s])}</span>{" "}
                  <span className={styles.note}>{t(ABOUT[s])}</span>
                </span>
              ),
            }))}
          />
        </Field>
      )}
      <Field
        label={t("sbLines.name")} required
        hint={gone ? t("sbLines.comesBack") : picked?.note || undefined}
        error={tried ? nameWrong : undefined}
      >
        <Input
          ref={nameBox} value={name} maxLength={NAME_MAX} autoFocus={line != null}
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
        <div>
          <Checkbox checked={counted} onChange={setTick}>
            {t(side === "sales" ? "sbLines.isSales" : "sbLines.isExpense")}
          </Checkbox>
          {was != null && was !== counted && (
            <p className={styles.note}>{t("sbLines.pastMonths")}</p>
          )}
        </div>
      )}
      <ModalActions>
        <Button type="button" tone="secondary" onClick={onCancel} disabled={busy}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy}>
          {t(line ? "common.save" : "sbLines.add")}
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
  // Asked first: a delete, and a line the register fills going off.
  const [asking, setAsking] = useState<Asking | null>(null);
  const [error, setError] = useState<string | null>(null);
  const top = useRef<HTMLDivElement>(null);

  const lines = linesOf(data, side);
  // The store's own first: they are what the tab is for.
  const groups = [
    { key: "own", title: null, lines: lines.filter((l) => l.custom) },
    { key: "there", title: t("sbLines.thereTitle"), lines: lines.filter((l) => !l.custom) },
  ].filter((g) => g.lines.length > 0);

  async function run(call: () => Promise<Lines>, message: string) {
    setBusy(true);
    setError(null);
    try {
      onChange(await call());
      toast({ message, tone: "success" });
      setAsking(null);
    } catch (err) {
      setAsking(null);
      refuse(apiErrorMessage(err, t("sbLines.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  /** Said over the list, which may be scrolled down to its last line. */
  function refuse(message: string) {
    setError(message);
    showFirstError(top.current ?? undefined);
  }

  function show(line: StoreBookSheetLine, on: boolean) {
    // A built-in one and one of the store's own are never on together
    // under one name, as this person reads it (the server knows the
    // English one).
    const other = on && lines.find((l) => l.custom && sameName(nameOf(l), nameOf(line)));
    if (other) {
      refuse(t("srv.lineOwnThere", { name: nameOf(other) }));
      return;
    }
    void run(
      () => updateStoreBookLine(line.key, { hidden: !on }),
      t(on ? "sbLines.onToast" : "sbLines.offToast", { name: nameOf(line) }),
    );
  }

  /** The register would go on filling it, or a formula would lose a
   *  part: the person reads what is on it before anything is asked. */
  function askDelete(line: StoreBookSheetLine) {
    const name = nameOf(line);
    if (line.departments.length > 0) {
      refuse(t("srv.lineDepartments", { name, names: line.departments.join(", ") }));
    } else if (line.payment_types.length > 0) {
      refuse(t("srv.linePayments", { name, names: line.payment_types.join(", ") }));
    } else if (line.used_by != null) {
      refuse(t("srv.lineUsedBy", { name, user: line.used_by }));
    } else {
      setError(null);
      setAsking({ what: "delete", line });
    }
  }

  const asked = asking?.line;
  const name = asked ? nameOf(asked) : "";
  return (
    <>
      <div ref={top}>
        {error && (
          <div data-save-error tabIndex={-1} className={styles.refused}>
            <Alert tone="error">{error}</Alert>
          </div>
        )}
      </div>
      {groups.map((group) => (
        <section key={group.key} className={styles.section}>
          {group.title && (
            <>
              <h3 className={styles.sectionTitle}>{group.title}</h3>
              <p className={styles.intro}>{t("sbLines.intro")}</p>
            </>
          )}
          <ul className={styles.lines}>
            {group.lines.map((line) => (
              <li key={line.key} className={styles.line}>
                <span className={styles.lineText}>
                  <span className={styles.name}>{nameOf(line)}</span>
                  {LINE_HINT[line.key] && (
                    <span className={styles.note}>{t(LINE_HINT[line.key])}</span>
                  )}
                </span>
                {line.custom ? (
                  <RowActions
                    title={nameOf(line)}
                    actions={[
                      {
                        label: t("sbLines.rename"), disabled: busy,
                        onClick: () => onRename(line),
                      },
                      {
                        label: t("common.delete"), tone: "danger", perm: DELETE_PERM,
                        disabled: busy, onClick: () => askDelete(line),
                      },
                    ]}
                  />
                ) : line.always_on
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
                    >
                      <span className={styles.onOff}>
                        {t(line.hidden ? "sbLines.off" : "sbLines.on")}
                      </span>
                    </Switch>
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
        message={t(asked?.in_use ? "sbLines.deleteKeeps" : "sbLines.deleteBody")}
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

import { useId, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  addDefaultDepartments, useDefaultDepartments, type DefaultDepartment,
  type DefaultDepartments,
} from "../api/dayclose";
import { ApiError, apiErrorMessage } from "../lib/api";
import { fmtNumber } from "../lib/formatters";
import { goToNextBox } from "../lib/nextBox";
import { badPosCode, parsePosCodes } from "../lib/posCodes";
import { showFirstError } from "../lib/showFirstError";
import {
  Alert, Button, Checkbox, ErrorState, Field, Input, Loading, Modal,
  ModalActions, Pill, useToast,
} from "./ui";
import styles from "./DefaultDepartmentsModal.module.css";
import { t, tn, useT, type MessageKey } from "../i18n";

// Setup → Departments → "Import default departments" (owner,
// 2026-12-31): the departments every register sells on, made at once.
// Nothing is made before a person presses the button, and each number is
// in its box first: 1024 is fuel everywhere, any other is the one the
// register's own name fits, else the box is empty. Which ones and why:
// api/Modules/DayClose/Services/default_departments.py.

const ADD_PERM = "departments.create";

const GROUP_WORDS: Record<DefaultDepartment["type_group"], MessageKey> = {
  merchandise: "dept.group.merchandise",
  fuel: "dept.group.fuel",
  lottery: "dept.group.lottery",
  services: "dept.group.services",
  misc: "dept.group.misc",
};

/** What a person changed on a row; the rest is as it was offered. */
interface Edit { on?: boolean; text?: string }

/** What is wrong with a row's number. `twice`: it is in another row's
 *  box too, so a change there may put it right. */
interface Wrong { text: string; twice?: boolean }

/** The list came: the keyboard starts on its first tick, not on the X
 *  the popup opened with. */
function startHere(box: HTMLElement | null) {
  box?.querySelector<HTMLElement>("input:not(:disabled), button:not(:disabled)")
    ?.focus({ preventScroll: true });
}

export function DefaultDepartmentsModal({ open, onClose, onDone }: {
  open: boolean;
  onClose: () => void;
  /** They are made: the page reads its list again. */
  onDone: () => void;
}) {
  useT(); // re-render on a language switch
  const [busy, setBusy] = useState(false);
  return (
    <Modal
      open={open} onClose={onClose} size="lg" disabled={busy}
      title={t("deptDefaults.title")}
    >
      {open && (
        <Offered busy={busy} setBusy={setBusy} onClose={onClose} onDone={onDone} />
      )}
    </Modal>
  );
}

function Offered({ busy, setBusy, onClose, onDone }: {
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onClose: () => void;
  onDone: () => void;
}) {
  const list = useDefaultDepartments();
  if (list.data) {
    return (
      <DefaultsForm
        list={list.data} busy={busy} setBusy={setBusy}
        onClose={onClose} onDone={onDone}
      />
    );
  }
  return list.isError
    ? (
      <ErrorState
        message={t("deptDefaults.loadFailed")}
        onRetry={() => { void list.refetch(); }}
      />
    ) : <Loading />;
}

function DefaultsForm({ list, busy, setBusy, onClose, onDone }: {
  list: DefaultDepartments;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onClose: () => void;
  onDone: () => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const qc = useQueryClient();
  const [edits, setEdits] = useState<Record<string, Edit>>({});
  const [wrong, setWrong] = useState<Record<string, Wrong>>({});
  const [error, setError] = useState<string | null>(null);

  const rows = list.departments.map((d) => ({
    d,
    on: d.existing_name == null && (edits[d.key]?.on ?? !d.deleted),
    text: edits[d.key]?.text ?? d.pos_codes.join(", "),
  }));
  const picked = rows.filter((r) => r.on);
  const groups = [...new Set(rows.map((r) => r.d.type_group))];

  function change(key: string, edit: Edit) {
    setEdits((all) => ({ ...all, [key]: { ...all[key], ...edit } }));
    // The row being put right; another one stays marked.
    setWrong((all) => Object.fromEntries(
      Object.entries(all).filter(([k, one]) => k !== key && !one.twice),
    ));
  }

  /** What is wrong with the numbers, by row: no number, or one that is
   *  in an earlier box already. */
  function check(): Record<string, Wrong> {
    const found: Record<string, Wrong> = {};
    const whose = new Map<string, string>();
    for (const { d, text } of picked) {
      const codes = parsePosCodes(text);
      const bad = badPosCode(codes);
      const twice = codes.find((c) => whose.has(c));
      if (bad) found[d.key] = { text: t("dept.posInvalid", { code: bad }) };
      else if (twice) {
        found[d.key] = {
          text: t("deptDefaults.twice", { code: twice, name: whose.get(twice) ?? "" }),
          twice: true,
        };
      }
      for (const code of codes) if (!whose.has(code)) whose.set(code, d.name);
    }
    return found;
  }

  async function save(form: HTMLFormElement) {
    const found = check();
    setWrong(found);
    setError(null);
    if (Object.keys(found).length) { showFirstError(form); return; }
    setBusy(true);
    try {
      const done = await addDefaultDepartments(picked.map(({ d, text }) => ({
        key: d.key, pos_codes: parsePosCodes(text),
      })));
      toast({
        message: tn("deptDefaults.done", done.created, fmtNumber), tone: "success",
      });
      onDone();
    } catch (err) {
      const message = apiErrorMessage(err, t("deptDefaults.failed"));
      // A number of a department the store has: under its box.
      const taken = err instanceof ApiError && err.status === 409
        ? /^POS dept no (\S+)/.exec(err.message)?.[1] : undefined;
      const row = picked.find((r) => taken && parsePosCodes(r.text).includes(taken));
      if (row) setWrong({ [row.d.key]: { text: message } });
      else {
        setError(message);
        // Somebody made one meanwhile: show the list as it is now, with
        // what was typed kept, and the page behind it.
        if (err instanceof ApiError && err.status === 409) {
          await qc.invalidateQueries({ queryKey: ["dayclose"] });
        }
      }
      showFirstError(form);
    } finally {
      setBusy(false);
    }
  }

  if (rows.every((r) => r.d.existing_name != null) && !error) {
    return (
      <div className="ds-form" ref={startHere}>
        <Alert tone="success">{t("deptDefaults.allThere")}</Alert>
        <ModalActions>
          <Button type="button" onClick={onClose}>{t("common.close")}</Button>
        </ModalActions>
      </div>
    );
  }
  return (
    <form
      className="ds-form" noValidate ref={startHere}
      // Enter after a number goes on to the next box: only the button
      // makes them, all at once as they are.
      onKeyDown={(e) => {
        if (e.key !== "Enter" || !(e.target instanceof HTMLInputElement)) return;
        e.preventDefault();
        goToNextBox(e.currentTarget, e.target, "input[type=text]");
      }}
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && picked.length) void save(e.currentTarget);
      }}
    >
      <p className={styles.lead}>{t("deptDefaults.lead")}</p>
      {error && (
        <div data-save-error tabIndex={-1}><Alert tone="error">{error}</Alert></div>
      )}
      <div className={list.places ? styles.list : `${styles.list} ${styles.noSide}`}>
        <div className={styles.head} aria-hidden="true">
          <span>{t("dept.colDepartment")}</span>
          {list.places && <span>{t("dept.colGoes")}</span>}
          <span>{t("dept.posNo")}</span>
        </div>
        {groups.map((group) => (
          <section key={group} aria-label={t(GROUP_WORDS[group])}>
            <h3 className={styles.group}>{t(GROUP_WORDS[group])}</h3>
            <ul className={styles.rows}>
              {rows.filter((r) => r.d.type_group === group).map((r) => (
                <DefaultRow
                  key={r.d.key} row={r} places={list.places} busy={busy}
                  error={wrong[r.d.key]?.text} onChange={(edit) => change(r.d.key, edit)}
                />
              ))}
            </ul>
          </section>
        ))}
      </div>
      <ModalActions>
        <Button tone="secondary" type="button" disabled={busy} onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" perm={ADD_PERM} busy={busy} disabled={busy || !picked.length}>
          {picked.length
            ? tn("deptDefaults.add", picked.length, fmtNumber)
            : t("deptDefaults.nothing")}
        </Button>
      </ModalActions>
    </form>
  );
}

function DefaultRow({ row: { d, on, text }, places, busy, error, onChange }: {
  row: { d: DefaultDepartment; on: boolean; text: string };
  places: boolean;
  busy: boolean;
  error?: string;
  onChange: (edit: Edit) => void;
}) {
  useT(); // re-render on a language switch
  const there = d.existing_name != null;
  const noteId = useId();
  return (
    <li className={there ? `${styles.row} ${styles.there}` : styles.row}>
      <span className={styles.name}>
        <Checkbox
          checked={on} disabled={there || busy} onChange={(next) => onChange({ on: next })}
          // Nothing to tick, and still a name to read.
          style={there ? { opacity: 1 } : undefined} aria-describedby={noteId}
        >
          {d.name}
        </Checkbox>
        <span id={noteId} className={styles.note}>{noteOf(d, on, text)}</span>
      </span>
      {places && (
        <span>
          {/* One that is there is where the store put it. */}
          {!there && (
            <Pill tone={d.side === "out" ? "warning" : "accent"}>
              {d.side === "out" ? t("coa.way.out") : t("coa.way.in")}
            </Pill>
          )}
        </span>
      )}
      <span className={styles.number}>
        {!there && (
          <Field label="" error={error}>
            <Input
              type="text" inputMode="numeric" maxLength={200} value={text}
              className={styles.code} disabled={!on || busy}
              aria-label={t("deptDefaults.numberOf", { name: d.name })}
              onChange={(e) => onChange({ text: e.target.value })}
            />
          </Field>
        )}
      </span>
    </li>
  );
}

/** Under the name: why it has no tick, or where its number is from. */
function noteOf(d: DefaultDepartment, on: boolean, text: string): string {
  if (d.existing_name != null) {
    return d.existing_name.toLowerCase() === d.name.toLowerCase()
      ? t("deptDefaults.there")
      : t("deptDefaults.thereAs", { name: d.existing_name });
  }
  if (d.deleted && !on) return t("deptDefaults.deleted");
  if (!text.trim()) return t("deptDefaults.noNumber");
  if (text.trim() !== d.pos_codes.join(", ")) return "";
  if (d.fixed) return t("deptDefaults.sameEverywhere");
  return d.register_name ? t("deptDefaults.register", { name: d.register_name }) : "";
}

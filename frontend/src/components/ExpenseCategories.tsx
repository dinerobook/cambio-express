import { useId, useRef, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  addExpenseCategory, addStartingCategories, deleteExpenseCategory,
  refreshExpenses, renameExpenseCategory, useExpenseCategories,
  useStartingCategories, type ExpenseCategories as Categories,
  type ExpenseCategory, type ExpenseSection, type StartingCategory,
} from "../api/expenses";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { SECTIONS, expenseName } from "../lib/expenses";
import { fmtNumber } from "../lib/formatters";
import { showFirstError } from "../lib/showFirstError";
import {
  Alert, Button, Card, Checkbox, ConfirmDelete, ErrorState, Field, Input,
  Loading, Modal, ModalActions, RowActions, SegmentedControl, useToast,
} from "./ui";
import { tn, useT, type MessageKey } from "../i18n";
import fields from "./StoreBookLines.module.css";
import styles from "./ExpenseCategories.module.css";

// The Chart of accounts page's Expense categories tab: the names a
// Retail store picks from when it adds an expense or sorts a bank row,
// one card for Expenses and one for Other Income (owner, 2026-12-30).
// Retail's own list: nothing of the money services categories is here.
//
// Add, Edit and Delete, never an archive ("archive ka button q ha?
// remove aur add hona chiya na"). A deleted name leaves the pickers and
// stays on the amounts it is on; the same name added again is the old
// one back. The superadmin's names for the store's kind of shop are a
// list to tick, and none comes by itself. The rules are the server's
// (`api/Modules/RetailPL/Services/expense_categories.py`).

const EDIT = "expense_categories.update";
const TITLE: Record<ExpenseSection, MessageKey> = {
  expense: "sb.tab.expenses", income: "exp.income",
};
const ABOUT: Record<ExpenseSection, MessageKey> = {
  expense: "expCat.expenseAbout", income: "expCat.incomeAbout",
};
const NONE: Record<ExpenseSection, MessageKey> = {
  expense: "expCat.expenseNone", income: "expCat.incomeNone",
};

type Open = { what: "name"; row: ExpenseCategory | null } | { what: "start" };

export default function ExpenseCategories() {
  const t = useT();
  const client = useQueryClient();
  const { data, isError, error, refetch, isFetching } = useExpenseCategories();
  const starting = useStartingCategories(canDo(EDIT)).data?.rows ?? [];
  const [open, setOpen] = useState<Open | null>(null);
  const [deleting, setDeleting] = useState<ExpenseCategory | null>(null);
  const refresh = () => refreshExpenses(client);

  if (!data) {
    return isError ? (
      <ErrorState
        message={apiErrorMessage(error, t("expCat.loadFailed"))}
        onRetry={() => { void refetch(); }} busy={isFetching}
      />
    ) : <Loading />;
  }
  return (
    <>
      <div className={fields.top}>
        <p className={fields.about}>{t("expCat.about")}</p>
        <div className={styles.actions}>
          {starting.length > 0 && (
            <Button tone="secondary" perm={EDIT} onClick={() => setOpen({ what: "start" })}>
              {t("expCat.start")}
            </Button>
          )}
          <Button perm={EDIT} onClick={() => setOpen({ what: "name", row: null })}>
            {t("expCat.add")}
          </Button>
        </div>
      </div>
      <div className={fields.cards}>
        {SECTIONS.map((section) => (
          <SectionCard
            key={section} section={section} data={data}
            onEdit={(row) => setOpen({ what: "name", row })} onDelete={setDeleting}
          />
        ))}
      </div>
      {open?.what === "name" && (
        <NameForm
          row={open.row} onClose={() => setOpen(null)} onRefused={refresh}
          onSaved={() => { setOpen(null); refresh(); }}
        />
      )}
      {open?.what === "start" && (
        <StartForm
          rows={starting} onClose={() => setOpen(null)} onRefused={refresh}
          onSaved={() => { setOpen(null); refresh(); }}
        />
      )}
      <ConfirmDelete
        item={deleting}
        title={(c) => t("expCat.deleteTitle", { name: c.name })}
        message={(c) => t(c.used > 0 ? "expCat.deleteUsed" : "expCat.deleteUnused")}
        run={(c) => deleteExpenseCategory(c.id)}
        done={(c) => t("expCat.deleted", { name: c.name })}
        failed={t("expCat.deleteFailed")}
        onDone={refresh}
        onClose={() => setDeleting(null)}
      />
    </>
  );
}

function SectionCard({ section, data, onEdit, onDelete }: {
  section: ExpenseSection;
  data: Categories;
  onEdit: (row: ExpenseCategory) => void;
  onDelete: (row: ExpenseCategory) => void;
}) {
  const t = useT();
  const titleId = useId();
  const own = data.rows.filter((c) => c.section === section);
  const always = data.built_in.filter((c) => c.section === section);
  return (
    <Card className={fields.card}>
      <div role="group" aria-labelledby={titleId}>
        <div className={fields.head}>
          <div>
            <h2 id={titleId} className={fields.title}>{t(TITLE[section])}</h2>
            <p className={fields.note}>{t(ABOUT[section])}</p>
          </div>
        </div>
        {own.length === 0 && (
          <div className={fields.none}><p>{t(NONE[section])}</p></div>
        )}
        <ul className={fields.lines}>
          {own.map((c) => (
            <li key={c.id} className={fields.line}>
              <span className={fields.lineText}>
                <span className={fields.name}>{c.name}</span>
                <span className={fields.note}>
                  {c.used > 0 ? tn("expCat.used", c.used, fmtNumber) : t("expCat.unused")}
                </span>
              </span>
              <RowActions
                title={c.name}
                actions={[
                  { label: t("common.edit"), perm: EDIT, onClick: () => onEdit(c) },
                  {
                    label: t("common.delete"), tone: "danger",
                    perm: "expense_categories.delete", onClick: () => onDelete(c),
                  },
                ]}
              />
            </li>
          ))}
          {always.map((c) => (
            <li key={c.slug} className={fields.line}>
              <span className={fields.lineText}>
                <span className={fields.name}>{expenseName(c.slug, "")}</span>
                <span className={fields.note}>{t("expCat.always")}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}

/** Add a name, or change one. Where it goes is said once: a name never
 *  moves from what the store pays to what it earns. */
function NameForm({ row, onClose, onSaved, onRefused }: {
  row: ExpenseCategory | null;
  onClose: () => void;
  onSaved: () => void;
  onRefused: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [section, setSection] = useState<ExpenseSection | "">(row?.section ?? "");
  const [name, setName] = useState(row?.name ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const sides = useRef<HTMLDivElement>(null);
  const clean = name.trim();

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setTried(true);
    setError(null);
    if (!section) {
      sides.current?.querySelector("button")?.focus();
      return;
    }
    if (!clean) {
      showFirstError(form.current ?? undefined);
      return;
    }
    setBusy(true);
    try {
      const saved = await (row
        ? renameExpenseCategory(row.id, clean) : addExpenseCategory(clean, section));
      toast({
        message: t(row ? "expCat.saved" : "expCat.added", { name: saved.name }), tone: "success",
      });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("expCat.saveFailed")));
      showFirstError(form.current ?? undefined);
      onRefused();
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={t(row ? "expCat.editTitle" : "expCat.addTitle")}
    >
      <form ref={form} onSubmit={onSubmit} className="ds-form" noValidate>
        {error && (
          <div data-save-error tabIndex={-1}><Alert tone="error">{error}</Alert></div>
        )}
        {!row && (
          <Field
            group label={t("expCat.where")} required
            error={tried && !section ? t("expCat.whereNeeded") : undefined}
          >
            <SegmentedControl<ExpenseSection | "">
              ref={sides} fullWidth boxes disabled={busy}
              aria-label={t("expCat.where")}
              value={section} onChange={setSection}
              options={SECTIONS.map((s) => ({
                value: s,
                label: (
                  <span className={fields.side}>
                    <span className={fields.sideName}>{t(TITLE[s])}</span>{" "}
                    <span className={fields.note}>{t(ABOUT[s])}</span>
                  </span>
                ),
              }))}
            />
          </Field>
        )}
        <Field
          label={t("expCat.name")} required
          hint={row && row.used > 0 ? t("expCat.renameHint") : undefined}
          error={tried && !clean ? t("srv.nameNeeded") : undefined}
        >
          <Input
            value={name} maxLength={60} disabled={busy} autoFocus={row != null}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>{t(row ? "common.save" : "expCat.addTitle")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

/** The superadmin's names for the store's kind of shop, to tick
 *  (UI-STANDARDS "Ready-made rows a store picks from"). */
function StartForm({ rows, onClose, onSaved, onRefused }: {
  rows: StartingCategory[];
  onClose: () => void;
  onSaved: () => void;
  onRefused: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [ticked, setTicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const form = useRef<HTMLFormElement>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy || ticked.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const added = await addStartingCategories(ticked);
      toast({
        message: added > 0 ? tn("starter.addedCount", added, fmtNumber) : t("starter.nothingNew"),
        tone: "success",
      });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("expCat.saveFailed")));
      showFirstError(form.current ?? undefined);
      onRefused();
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} disabled={busy} title={t("expCat.start")}>
      <form ref={form} onSubmit={onSubmit} className="ds-form">
        {error && (
          <div data-save-error tabIndex={-1}><Alert tone="error">{error}</Alert></div>
        )}
        <p className={fields.intro}>{t("expCat.startHelp")}</p>
        {SECTIONS.map((section) => {
          const some = rows.filter((r) => r.section === section);
          return some.length === 0 ? null : (
            <fieldset key={section} className={styles.group}>
              <legend className={styles.legend}>{t(TITLE[section])}</legend>
              {some.map((r) => (
                <Checkbox
                  key={r.name} disabled={busy || r.have}
                  checked={r.have || ticked.includes(r.name)}
                  onChange={(on) => setTicked((was) => (
                    on ? [...was, r.name] : was.filter((n) => n !== r.name)
                  ))}
                >
                  {r.name}
                  {r.have && <span className={fields.note}> · {t("expCat.startHave")}</span>}
                </Checkbox>
              ))}
            </fieldset>
          );
        })}
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy} disabled={ticked.length === 0}>
            {ticked.length > 0
              ? tn("expCat.startAddCount", ticked.length, fmtNumber) : t("expCat.startAdd")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

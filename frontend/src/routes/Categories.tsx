import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  MONTHLY_SECTION_LABELS, createPLCategory, monthlyLineName,
  renamePLCategory, setPLCategoryArchived, updateMonthlyLabels,
  useMonthlyLabels, usePLCategories,
  type MonthlyLineLabel, type PLCategoryRow,
} from "../api/monthly";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { fmtNumber } from "../lib/formatters";
import {
  Alert, Button, Card, ConfirmDialog, ErrorState, Field, Input, Loading,
  Modal, ModalActions, PageHeader, PageShell, Pill, RowActions, Select,
  Table, SectionTitle, tdStyle, tdStyleRight, thStyle, thStyleRight,
  useToast, type RowActionItem,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, tn, useT } from "../i18n";
import styles from "./Categories.module.css";

// Setup → Categories (owner, 2026-12-16/18; Monthly INVARIANTS "Store
// categories"). ONE list of every P&L category, income then expenses:
// the built-in lines (rename, hide; never deleted) and the store's own
// (rename, archive), each with its sub-categories under it (two levels
// only). It replaced Monthly P&L › Categories.
//
// Every action saves at once in a popup or a click, so there is no
// page-level Save and nothing to guard. Renaming, hiding or archiving
// moves no money: rows on a category keep counting on it.

type Section = PLCategoryRow["section"];
// The two halves, as categories name them and as P&L lines do.
const SECTIONS: Section[] = ["income", "expense"];
const LINE_SECTIONS: Array<MonthlyLineLabel["section"]> = ["Income", "Expenses"];
const lineSection = (l: MonthlyLineLabel): Section =>
  SECTIONS[LINE_SECTIONS.indexOf(l.section)];

/** One parent a sub-category can sit under. */
interface Parent { slug: string; name: string; section: Section }

/** A row of the list: a built-in line or one of the store's. */
type Row =
  | { kind: "line"; line: MonthlyLineLabel; name: string; subs: PLCategoryRow[] }
  | { kind: "own"; cat: PLCategoryRow; subs: PLCategoryRow[] };

type Editing =
  | { mode: "add"; parent: Parent | null }
  | { mode: "rename-line"; line: MonthlyLineLabel; name: string }
  | { mode: "rename-own"; cat: PLCategoryRow };

export default function Categories() {
  useT();
  const identity = getCurrentIdentity();
  const qc = useQueryClient();
  const toast = useToast();
  const labels = useMonthlyLabels();
  const cats = usePLCategories();
  const [editing, setEditing] = useState<Editing | null>(null);
  const [archiving, setArchiving] = useState<PLCategoryRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (identity?.store_id == null) {
    return (
      <PageShell>
        <PageHeader title={t("cats.title")} />
        <p>{t("cats.signIn")}</p>
      </PageShell>
    );
  }

  function refresh() {
    // The bank picker, the statement and every month read these.
    void qc.invalidateQueries({ queryKey: ["monthly"] });
    void qc.invalidateQueries({ queryKey: ["bank"] });
  }

  async function run(work: () => Promise<unknown>, done: string) {
    setBusy(true);
    setErr(null);
    try {
      await work();
      toast({ message: done, tone: "success" });
      refresh();
    } catch (e) {
      setErr(apiErrorMessage(e, t("storeCat.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const loading = labels.isLoading || cats.isLoading;
  const failed = labels.isError ? labels : cats.isError ? cats : null;
  const all = cats.data?.rows ?? [];
  const lines = (labels.data?.lines ?? [])
    // An unnamed blank slot is a placeholder, not a category: a store
    // adds its own instead. A named one stays (it is the store's).
    .filter((l) => !l.is_slot || l.is_custom);
  const subsOf = (slug: string) => all.filter((c) => c.parent === slug);
  const lineName = (l: MonthlyLineLabel) => monthlyLineName(l.field, l.label);

  function rowsFor(section: Section): Row[] {
    return [
      ...lines.filter((l) => lineSection(l) === section).map((l): Row => ({
        kind: "line", line: l, name: lineName(l), subs: subsOf(l.field),
      })),
      ...all.filter((c) => !c.parent && c.section === section).map((c): Row => ({
        kind: "own", cat: c, subs: subsOf(c.slug),
      })),
    ];
  }

  function lineActions(l: MonthlyLineLabel, name: string): RowActionItem[] {
    return [
      {
        label: t("storeCat.rename"), perm: "monthly.update",
        onClick: () => { setErr(null); setEditing({ mode: "rename-line", line: l, name }); },
      },
      ...(l.bank_taggable && !l.hidden ? [{
        label: t("cats.addSub"), perm: "monthly.update",
        onClick: () => {
          setErr(null);
          setEditing({ mode: "add", parent: { slug: l.field, name, section: lineSection(l) } });
        },
      }] : []),
      {
        label: t(l.hidden ? "cats.show" : "cats.hide"), perm: "monthly.update", busy,
        onClick: () => run(
          () => updateMonthlyLabels({}, { [l.field]: !l.hidden }),
          t(l.hidden ? "cats.shown" : "cats.hidden", { name }),
        ),
      },
    ];
  }

  function ownActions(c: PLCategoryRow, top: boolean): RowActionItem[] {
    return [
      {
        label: t("storeCat.rename"), perm: "monthly.update",
        onClick: () => { setErr(null); setEditing({ mode: "rename-own", cat: c }); },
      },
      ...(top && !c.archived ? [{
        label: t("cats.addSub"), perm: "monthly.update",
        onClick: () => {
          setErr(null);
          setEditing({ mode: "add", parent: { slug: c.slug, name: c.name, section: c.section } });
        },
      }] : []),
      c.archived ? {
        label: t("storeCat.restore"), perm: "monthly.update", busy,
        onClick: () => run(
          () => setPLCategoryArchived(c.id, false), t("storeCat.restored", { name: c.name }),
        ),
      } : {
        label: t("storeCat.archive"), perm: "monthly.update",
        tone: "danger" as const, onClick: () => setArchiving(c),
      },
    ];
  }

  function subRow(c: PLCategoryRow) {
    return (
      <tr key={c.slug} className={c.archived ? styles.muted : undefined}>
        <td style={tdStyle}>
          <span className={styles.sub}>{c.name}</span>
          {c.archived && <Pill tone="neutral">{t("storeCat.archivedPill")}</Pill>}
        </td>
        <td style={tdStyle}>{t("cats.kindSub")}</td>
        <td style={tdStyleRight}>{tn("storeCat.rows", c.in_use, fmtNumber)}</td>
        <td style={tdStyle}><RowActions actions={ownActions(c, false)} /></td>
      </tr>
    );
  }

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={t("cats.title")}
        subtitle={t("cats.subtitle")}
        actions={(
          <Button
            tone="primary" perm="monthly.update"
            onClick={() => { setErr(null); setEditing({ mode: "add", parent: null }); }}
          >
            {t("storeCat.add")}
          </Button>
        )}
      />

      {loading && <Loading />}
      {failed && (
        <ErrorState
          message={apiErrorMessage(failed.error, t("storeCat.loadFailed"))}
          onRetry={() => { void labels.refetch(); void cats.refetch(); }}
        />
      )}
      {err && <Alert tone="error">{err}</Alert>}

      {!loading && !failed && SECTIONS.map((key, i) => (
        <Card key={key}>
          <SectionTitle>{t(MONTHLY_SECTION_LABELS[LINE_SECTIONS[i]])}</SectionTitle>
          <Table>
              <thead>
                <tr>
                  <th style={thStyle}>{t("storeCat.colName")}</th>
                  <th style={thStyle}>{t("cats.colKind")}</th>
                  <th style={thStyleRight}>{t("storeCat.colUsed")}</th>
                  <th style={thStyle} aria-label={t("common.actions")} />
                </tr>
              </thead>
              <tbody>
                {rowsFor(key).flatMap((r) => r.kind === "line" ? [
                  <tr key={r.line.field} className={r.line.hidden ? styles.muted : undefined}>
                    <td style={tdStyle}>
                      <span className={styles.name}>{r.name}</span>
                      {r.line.hidden && <Pill tone="neutral">{t("cats.hiddenPill")}</Pill>}
                    </td>
                    <td style={tdStyle}>{t("cats.kindBuiltIn")}</td>
                    <td style={tdStyleRight} />
                    <td style={tdStyle}><RowActions actions={lineActions(r.line, r.name)} /></td>
                  </tr>,
                  ...r.subs.map(subRow),
                ] : [
                  <tr key={r.cat.slug} className={r.cat.archived ? styles.muted : undefined}>
                    <td style={tdStyle}>
                      <span className={styles.name}>{r.cat.name}</span>
                      {r.cat.archived && <Pill tone="neutral">{t("storeCat.archivedPill")}</Pill>}
                    </td>
                    <td style={tdStyle}>{t("cats.kindOwn")}</td>
                    <td style={tdStyleRight}>{tn("storeCat.rows", r.cat.in_use, fmtNumber)}</td>
                    <td style={tdStyle}><RowActions actions={ownActions(r.cat, true)} /></td>
                  </tr>,
                  ...r.subs.map(subRow),
                ])}
              </tbody>
          </Table>
        </Card>
      ))}

      {editing && (
        <CategoryForm
          editing={editing}
          onClose={() => setEditing(null)}
          onSaved={(message) => {
            setEditing(null);
            toast({ message, tone: "success" });
            refresh();
          }}
        />
      )}

      <ConfirmDialog
        open={archiving != null}
        title={t("storeCat.archiveTitle", { name: archiving?.name ?? "" })}
        message={t("storeCat.archiveBody")}
        confirmLabel={t("storeCat.archive")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => {
          const c = archiving;
          if (!c) return;
          setArchiving(null);
          void run(() => setPLCategoryArchived(c.id, true), t("storeCat.archived", { name: c.name }));
        }}
        onCancel={() => setArchiving(null)}
      />
    </PageShell>
  );
}

/** Add a category (top level, or a sub-category under `parent`), or
 *  rename one, in a popup. The section is chosen once, and a
 *  sub-category always takes its parent's: moving money between
 *  halves would rewrite every closed month it counted in. */
function CategoryForm({
  editing, onClose, onSaved,
}: {
  editing: Editing;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const start = editing.mode === "rename-own" ? editing.cat.name
    : editing.mode === "rename-line" ? editing.name : "";
  const [name, setName] = useState(start);
  const [section, setSection] = useState<Section>("expense");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const line = editing.mode === "rename-line" ? editing.line : null;
  const parent = editing.mode === "add" ? editing.parent : null;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      if (editing.mode === "rename-line") {
        // The shipped name back = "" (the server's reset).
        const value = name.trim() === editing.line.default_label ? "" : name;
        await updateMonthlyLabels({ [editing.line.field]: value });
        onSaved(t("storeCat.renamed", { name: name.trim() || editing.line.default_label }));
      } else if (editing.mode === "rename-own") {
        const res = await renamePLCategory(editing.cat.id, name);
        onSaved(t("storeCat.renamed", { name: res.category.name }));
      } else {
        const res = await createPLCategory(name, parent?.section ?? section, parent?.slug);
        onSaved(t("storeCat.added", { name: res.category.name }));
      }
    } catch (e2) {
      setErr(apiErrorMessage(e2, t("storeCat.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const title = editing.mode === "add"
    ? (parent ? t("cats.addSubTitle", { name: parent.name }) : t("storeCat.addTitle"))
    : t("storeCat.renameTitle");
  // A built-in line can always go back to its shipped name.
  const blankOk = line != null;
  return (
    <Modal open onClose={onClose} disabled={busy} title={title}>
      <form onSubmit={onSubmit} className="ds-form">
        {err && <Alert tone="error">{err}</Alert>}
        <Field
          label={t("storeCat.colName")} required={!blankOk}
          hint={line ? t("cats.shippedHint", { name: monthlyLineName(line.field, line.default_label) }) : undefined}
        >
          <Input
            value={name} maxLength={60} autoFocus
            placeholder={line ? monthlyLineName(line.field, line.default_label) : undefined}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        {editing.mode === "add" && !parent && (
          <Field label={t("storeCat.colSection")} hint={t("storeCat.sectionHint")}>
            <Select value={section} onChange={(e) => setSection(e.target.value as Section)}>
              <option value="expense">{t("storeCat.expense")}</option>
              <option value="income">{t("storeCat.income")}</option>
            </Select>
          </Field>
        )}
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" tone="primary" disabled={busy || (!blankOk && name.trim() === "")}>
            {busy ? t("common.saving") : editing.mode === "add" ? t("storeCat.add") : t("storeCat.saveName")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { MONTHLY_LINES, STARTER_KINDS } from "../api/monthly";
import type { components } from "../api/openapi";
import {
  Alert, Button, ConfirmDialog, Empty, ErrorState, Field, Input, Modal,
  ModalActions, PageHeader, PageShell, PageSkeleton, RowActions, Section,
  Select, TabsBar, TabsButton, Table, tdStyle, thStyle, useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, useT } from "../i18n";
import styles from "./Categories.module.css";

// /superadmin/category-templates — the P&L categories a store can
// start with, one list per kind of business (owner, 2026-12-18: "set it
// up on the superadmin of the software side"). A store takes one or
// more lists on Setup → Categories; changing a list changes no store
// (Monthly INVARIANTS "Starting categories").

type Row = components["schemas"]["CategoryTemplateRow"];
type List = components["schemas"]["CategoryTemplateListResponse"];
type Section = Row["section"];

const URL = "/api/v2/superadmin/category-templates";
const KEY = ["superadmin", "category-templates"] as const;

/** The built-in P&L lines a starting category can sit under. */
const BUILT_IN = MONTHLY_LINES.filter((l) => l.editable && l.section !== "Cash flow");

export default function SuperadminCategoryTemplates() {
  useT();
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery<List>({
    queryKey: KEY,
    queryFn: () => api<List>(URL),
    enabled: canDo("sa_category_templates.read"),
  });
  const [kind, setKind] = useState("msb");
  const [editing, setEditing] = useState<Row | "new" | null>(null);
  const [deleting, setDeleting] = useState<Row | null>(null);
  const [busy, setBusy] = useState(false);
  const title = navWord("Starting categories");

  if (list.isLoading) return <PageSkeleton />;
  const rows = (list.data?.rows ?? []).filter((r) => r.business_type === kind);
  const tops = rows.filter((r) => !r.parent || !rows.some((p) => p.name === r.parent));
  const ordered = tops.flatMap((r) => [r, ...rows.filter((c) => c.parent === r.name)]);
  const lineName = (field: string) => {
    const l = MONTHLY_LINES.find((x) => x.key === field);
    return l ? t(l.label) : field;
  };

  async function onDelete(row: Row) {
    setBusy(true);
    try {
      await api(`${URL}/${row.id}`, { method: "DELETE" });
      toast({ message: t("starter.deleted", { name: row.name }), tone: "success" });
      void qc.invalidateQueries({ queryKey: KEY });
    } catch (e) {
      toast({ message: apiErrorMessage(e, t("starter.saveFailed")), tone: "error" });
    } finally {
      setBusy(false);
      setDeleting(null);
    }
  }

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={title}
        subtitle={t("starter.subtitle")}
        actions={(
          <Button perm="sa_category_templates.create" onClick={() => setEditing("new")}>
            {t("starter.add")}
          </Button>
        )}
      />
      {list.isError && (
        <ErrorState
          message={apiErrorMessage(list.error, t("starter.loadFailed"))}
          onRetry={() => { void list.refetch(); }}
        />
      )}
      <TabsBar>
        {STARTER_KINDS.map((k) => (
          <TabsButton key={k.key} active={kind === k.key} onClick={() => setKind(k.key)}>
            {t(k.label)}
          </TabsButton>
        ))}
      </TabsBar>
      <Section>
        {ordered.length === 0 ? (
          <Empty>{t("starter.none")}</Empty>
        ) : (
          <Table>
            <thead>
              <tr>
                <th style={thStyle}>{t("storeCat.colName")}</th>
                <th style={thStyle}>{t("storeCat.colSection")}</th>
                <th style={thStyle}>{t("starter.colUnder")}</th>
                <th style={thStyle} aria-label={t("common.actions")} />
              </tr>
            </thead>
            <tbody>
              {ordered.map((r) => {
                const sub = r.parent && rows.some((p) => p.name === r.parent);
                return (
                  <tr key={r.id}>
                    <td style={tdStyle}>
                      <span className={sub ? styles.sub : styles.name}>{r.name}</span>
                    </td>
                    <td style={tdStyle}>
                      {t(r.section === "income" ? "storeCat.income" : "storeCat.expense")}
                    </td>
                    <td style={tdStyle}>{r.parent ? (sub ? r.parent : lineName(r.parent)) : ""}</td>
                    <td style={tdStyle}>
                      <RowActions actions={[
                        { label: t("common.edit"), perm: "sa_category_templates.update", onClick: () => setEditing(r) },
                        {
                          label: t("common.delete"), perm: "sa_category_templates.delete",
                          tone: "danger", onClick: () => setDeleting(r),
                        },
                      ]} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        )}
      </Section>

      {editing && (
        <TemplateForm
          row={editing === "new" ? null : editing}
          kind={kind}
          tops={rows.filter((r) => !r.parent && (editing === "new" || r.id !== editing.id))}
          onClose={() => setEditing(null)}
          onSaved={(name) => {
            setEditing(null);
            toast({ message: t("starter.saved", { name }), tone: "success" });
            void qc.invalidateQueries({ queryKey: KEY });
          }}
        />
      )}
      <ConfirmDialog
        open={deleting != null}
        title={t("starter.deleteTitle", { name: deleting?.name ?? "" })}
        message={t("starter.deleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { if (deleting) void onDelete(deleting); }}
        onCancel={() => setDeleting(null)}
      />
    </PageShell>
  );
}

/** Add or change one starting category, in a popup. Under a built-in
 *  line or another category of the list, it takes that half. */
function TemplateForm({
  row, kind, tops, onClose, onSaved,
}: {
  row: Row | null;
  kind: string;
  tops: Row[];
  onClose: () => void;
  onSaved: (name: string) => void;
}) {
  const [name, setName] = useState(row?.name ?? "");
  const [section, setSection] = useState<Section>(row?.section ?? "expense");
  const [parent, setParent] = useState(row?.parent ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const json = { business_type: kind, section, name, parent };
      const res = await api<{ row: Row }>(row ? `${URL}/${row.id}` : URL, {
        method: row ? "PUT" : "POST", json,
      });
      onSaved(res.row.name);
    } catch (e2) {
      setErr(apiErrorMessage(e2, t("starter.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={row ? t("starter.editTitle") : t("starter.add")}
    >
      <form onSubmit={onSubmit} className="ds-form">
        {err && <Alert tone="error">{err}</Alert>}
        <Field label={t("storeCat.colName")} required>
          <Input value={name} maxLength={60} autoFocus onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("starter.colUnder")} hint={t("starter.underHint")}>
          <Select value={parent} onChange={(e) => setParent(e.target.value)}>
            <option value="">{t("starter.topLevel")}</option>
            {tops.map((r) => <option key={r.id} value={r.name}>{r.name}</option>)}
            {BUILT_IN.map((l) => <option key={l.key} value={l.key}>{t(l.label)}</option>)}
          </Select>
        </Field>
        {!parent && (
          <Field label={t("storeCat.colSection")}>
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
          <Button type="submit" tone="primary" disabled={busy || name.trim() === ""}>
            {busy ? t("common.saving") : t("common.save")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

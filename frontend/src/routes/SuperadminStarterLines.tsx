import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { typeName } from "../lib/departmentTypes";
import { LINE_COLUMNS, STARTER_LEVELS } from "../lib/storeBookLines";
import type { StarterLevel, StarterLineRow, StoreBookLineColumn } from "../api/storebook";
import type { components } from "../api/openapi";
import {
  Alert, Button, ConfirmDialog, DataTable, ErrorState, Field, Input, Modal,
  ModalActions, PageHeader, PageShell, PageSkeleton, RowActions, Section,
  Select, useToast, type DataColumn,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, useT } from "../i18n";

// /superadmin/starter-lines — the ready-made Daily book lines (owner,
// 2026-12-22: the superadmin prepares the Retail setup, basic to
// advanced; each store takes what it needs and changes or adds the
// rest itself). A store ticks them on Chart of accounts → Lines;
// changing the list changes no store
// (api/Modules/StoreBook/Services/starter_lines.py).

type List = components["schemas"]["StarterLineListResponse"];
type TypeList = components["schemas"]["DepartmentTypeListResponse"];

const URL = "/api/v2/superadmin/starter-lines";
const KEY = ["superadmin", "starter-lines"] as const;
const PERM = "sa_starter_lines";
const NAME_MAX = 40;
const NOTE_MAX = 160;

export default function SuperadminStarterLines() {
  useT(); // re-render on a language switch
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery<List>({
    queryKey: KEY,
    queryFn: () => api<List>(URL),
    enabled: canDo(`${PERM}.read`),
  });
  // Only for a type's name and the form's choices; someone without the
  // Department types box still sees and edits the list.
  const types = useQuery<TypeList>({
    queryKey: ["superadmin", "department-types"],
    queryFn: () => api<TypeList>("/api/v2/superadmin/department-types"),
    enabled: canDo("sa_department_types.read"),
  }).data?.types;
  const [editing, setEditing] = useState<StarterLineRow | "new" | null>(null);
  const [deleting, setDeleting] = useState<StarterLineRow | null>(null);
  const [busy, setBusy] = useState(false);

  if (list.isLoading) return <PageSkeleton />;

  async function onDelete(row: StarterLineRow) {
    setBusy(true);
    try {
      await api(`${URL}/${row.id}`, { method: "DELETE" });
      toast({ message: t("starterLine.deleted", { name: row.name }), tone: "success" });
      void qc.invalidateQueries({ queryKey: KEY });
    } catch (e) {
      toast({ message: apiErrorMessage(e, t("starterLine.saveFailed")), tone: "error" });
    } finally {
      setBusy(false);
      setDeleting(null);
    }
  }

  const columnName = (key: string) => {
    const c = LINE_COLUMNS.find((x) => x.key === key);
    return c ? t(c.label) : key;
  };
  const columns: DataColumn<StarterLineRow>[] = [
    {
      key: "name", header: t("coa.lines.name"), label: t("coa.lines.name"),
      render: (r) => r.name,
    },
    {
      key: "column", header: t("coa.lines.column"), label: t("coa.lines.column"),
      render: (r) => columnName(r.column),
    },
    {
      key: "type", header: t("starterLine.type"), label: t("starterLine.type"),
      render: (r) => (r.type_key
        ? typeName(r.type_key, types)
        : <span className="ds-muted">{t("starterLine.typeNone")}</span>),
    },
    {
      key: "note", header: t("starterLine.note"), label: t("starterLine.note"),
      render: (r) => r.note,
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <RowActions
          title={r.name}
          actions={[{
            label: t("common.delete"), perm: `${PERM}.delete`,
            tone: "danger", onClick: () => setDeleting(r),
          }]}
        />
      ),
    },
  ];

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Starting lines")}
        subtitle={t("starterLine.subtitle")}
        actions={(
          <Button perm={`${PERM}.create`} onClick={() => setEditing("new")}>
            {t("starterLine.add")}
          </Button>
        )}
      />
      {list.isError && (
        <ErrorState
          message={apiErrorMessage(list.error, t("starterLine.loadFailed"))}
          onRetry={() => { void list.refetch(); }}
        />
      )}
      {list.data && STARTER_LEVELS.map((level) => (
        <Section key={level.key} title={t(level.label)}>
          <DataTable
            columns={columns}
            rows={list.data.rows.filter((r) => r.level === level.key)}
            rowKey={(r) => r.id}
            onRowClick={canDo(`${PERM}.update`) ? (r) => setEditing(r) : undefined}
            rowLabel={(r) => t("common.openNamed", { name: r.name })}
            emptyTitle={t("starterLine.none")}
          />
        </Section>
      ))}

      {editing && (
        <StarterForm
          row={editing === "new" ? null : editing}
          types={types}
          onClose={() => setEditing(null)}
          onSaved={(name) => {
            setEditing(null);
            toast({ message: t("starterLine.saved", { name }), tone: "success" });
            void qc.invalidateQueries({ queryKey: KEY });
          }}
        />
      )}
      <ConfirmDialog
        open={deleting != null}
        title={t("starterLine.deleteTitle", { name: deleting?.name ?? "" })}
        message={t("starterLine.deleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { if (deleting) void onDelete(deleting); }}
        onCancel={() => setDeleting(null)}
      />
    </PageShell>
  );
}

/** Add or change one ready-made line, in a popup. A line for a
 *  department type sits on the side that type says, so its column is
 *  not asked. */
function StarterForm({
  row, types, onClose, onSaved,
}: {
  row: StarterLineRow | null;
  types: TypeList["types"] | undefined;
  onClose: () => void;
  onSaved: (name: string) => void;
}) {
  const [name, setName] = useState(row?.name ?? "");
  const [level, setLevel] = useState<StarterLevel>(row?.level ?? "basic");
  const [column, setColumn] = useState<StoreBookLineColumn>(row?.column ?? "sales");
  const [type, setType] = useState(row?.type_key ?? "");
  const [note, setNote] = useState(row?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // A type with a built-in place (merchandise, fuel) needs no line.
  const choices = (types ?? []).filter((x) => !x.book_line);
  const known = !type || choices.some((x) => x.key === type);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy || !name.trim()) return;
    setBusy(true);
    setErr(null);
    // Its kind of money follows the column or the type unless both
    // stayed as they were.
    const same = row != null && row.column === column && (row.type_key ?? "") === type;
    try {
      const res = await api<{ row: StarterLineRow }>(row ? `${URL}/${row.id}` : URL, {
        method: row ? "PUT" : "POST",
        json: {
          level, name: name.trim(), column, note: note.trim(),
          type_key: type || null, category: same ? row.category : null,
        },
      });
      onSaved(res.row.name);
    } catch (e2) {
      setErr(apiErrorMessage(e2, t("starterLine.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={row ? t("starterLine.editTitle") : t("starterLine.add")}
    >
      <form onSubmit={onSubmit} className="ds-form">
        {err && <Alert tone="error">{err}</Alert>}
        <Field label={t("coa.lines.name")} required>
          <Input
            value={name} maxLength={NAME_MAX} autoFocus required
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label={t("starterLine.level")}>
          <Select value={level} onChange={(e) => setLevel(e.target.value as StarterLevel)}>
            {STARTER_LEVELS.map((l) => (
              <option key={l.key} value={l.key}>{t(l.label)}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("starterLine.type")} hint={t("starterLine.typeHint")}>
          <Select value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">{t("starterLine.typeNone")}</option>
            {!known && <option value={type}>{typeName(type, types)}</option>}
            {choices.map((x) => (
              <option key={x.key} value={x.key}>{typeName(x.key, types)}</option>
            ))}
          </Select>
        </Field>
        {!type && (
          <Field label={t("coa.lines.column")}>
            <Select
              value={column}
              onChange={(e) => setColumn(e.target.value as StoreBookLineColumn)}
            >
              {LINE_COLUMNS.map((c) => (
                <option key={c.key} value={c.key}>{t(c.label)}</option>
              ))}
            </Select>
          </Field>
        )}
        <Field label={t("starterLine.note")} hint={t("starterLine.noteHint")}>
          <Input
            value={note} maxLength={NOTE_MAX}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy || name.trim() === ""}>
            {t("common.save")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { STARTER_LEVELS } from "../lib/storeBookLines";
import type { StarterLevel, StarterLineRow, StoreBookLineColumn } from "../api/storebook";
import type { components } from "../api/openapi";
import {
  Alert, Button, Card, ConfirmDialog, DataTable, ErrorState, Field, Input,
  Modal, ModalActions, PageHeader, PageShell, PageSkeleton, RowActions,
  Section, Select, useToast, type DataColumn,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, useT } from "../i18n";

// /superadmin/starter-lines — the ready-made Daily book fields (owner,
// 2026-12-22: the superadmin prepares the Retail setup, basic to
// advanced; each store takes what it needs and changes or adds the
// rest itself). "Add field" on a store's Chart of accounts → Custom
// fields offers them; changing the list changes no store
// (api/Modules/StoreBook/Services/starter_lines.py).

type List = components["schemas"]["StarterLineListResponse"];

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

  const columns: DataColumn<StarterLineRow>[] = [
    {
      key: "name", header: t("sbLines.name"), label: t("sbLines.name"),
      render: (r) => r.name,
    },
    {
      key: "column", header: t("starterLine.column"), label: t("starterLine.column"),
      render: (r) => t(`sb.col.${r.column}`),
    },
    {
      key: "note", header: t("starterLine.note"), label: t("starterLine.note"),
      render: (r) => (
        <div>
          {r.note}
          {/* Lottery, money orders: with a register the department's own
              In or Out makes the line, so it is not offered there. */}
          {r.from_register && (
            <div className="ds-muted">{t("starterLine.byHand")}</div>
          )}
        </div>
      ),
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
        title={navWord("Starting fields")}
        tip={t("starterLine.subtitle")}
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
          <Card>
            <DataTable
              columns={columns}
              rows={list.data.rows.filter((r) => r.level === level.key)}
              rowKey={(r) => r.id}
              onRowClick={canDo(`${PERM}.update`) ? (r) => setEditing(r) : undefined}
              rowLabel={(r) => t("common.openNamed", { name: r.name })}
              emptyTitle={t("starterLine.none")}
            />
          </Card>
        </Section>
      ))}

      {editing && (
        <StarterForm
          row={editing === "new" ? null : editing}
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

/** Add or change one ready-made line, in a popup. */
function StarterForm({
  row, onClose, onSaved,
}: {
  row: StarterLineRow | null;
  onClose: () => void;
  onSaved: (name: string) => void;
}) {
  const [name, setName] = useState(row?.name ?? "");
  const [level, setLevel] = useState<StarterLevel>(row?.level ?? "basic");
  const [column, setColumn] = useState<StoreBookLineColumn>(row?.column ?? "sales");
  const [note, setNote] = useState(row?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy || !name.trim()) return;
    setBusy(true);
    setErr(null);
    // Its kind of money follows the column unless that stayed.
    const same = row != null && row.column === column;
    try {
      const res = await api<{ row: StarterLineRow }>(row ? `${URL}/${row.id}` : URL, {
        method: row ? "PUT" : "POST",
        json: {
          level, name: name.trim(), column, note: note.trim(),
          category: same ? row.category : null,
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
      title={t(row ? "starterLine.editTitle" : "starterLine.addTitle")}
    >
      <form onSubmit={onSubmit} className="ds-form">
        {err && <Alert tone="error">{err}</Alert>}
        <Field label={t("sbLines.name")} required>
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
        <Field label={t("starterLine.column")}>
          <Select
            value={column}
            onChange={(e) => setColumn(e.target.value as StoreBookLineColumn)}
          >
            <option value="sales">{t("sb.col.sales")}</option>
            <option value="tenders">{t("sb.col.tenders")}</option>
          </Select>
        </Field>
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
            {t(row ? "common.save" : "starterLine.addTitle")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

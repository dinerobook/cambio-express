import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import type { components } from "../api/openapi";
import {
  Alert, Button, Card, Checkbox, ConfirmDelete, DataTable, Field, Input,
  Modal, ModalActions, PageHeader, PageShell, Pill, RowActions, Select,
  useToast, type DataColumn,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, useT } from "../i18n";

// /superadmin/products — the products every store shares, by UPC
// (owner, 2026-12-25): the name and size a scan fills in at a store.
// A corrected name reaches the store items still carrying the old one;
// "Checked" is the platform's own mark, no store sees it
// (api/Modules/Catalog/Services/product_admin.py).

type Product = components["schemas"]["UniversalProductRow"];
type List = components["schemas"]["ProductListResponse"];

const URL = "/api/v2/superadmin/products";
const KEY = ["superadmin", "products"] as const;
const PERM = "sa_products";

export default function SuperadminProducts() {
  useT(); // re-render on a language switch
  const qc = useQueryClient();
  const toast = useToast();
  const filters = useUrlFilterState({ q: "", checked: "" }, {
    pageSizeKey: "superadmin-products",
    defaultSort: { key: "name", direction: "asc" },
  });
  const qs = new URLSearchParams({
    page: String(filters.page), per_page: String(filters.perPage),
  });
  if (filters.params.q) qs.set("q", filters.params.q);
  if (filters.params.checked) qs.set("checked", filters.params.checked);
  if (filters.sort) {
    qs.set("sort", filters.sort.key);
    qs.set("dir", filters.sort.direction);
  }
  const list = useQuery<List>({
    queryKey: [...KEY, qs.toString()],
    queryFn: () => api<List>(`${URL}?${qs}`),
    enabled: canDo(`${PERM}.read`),
    placeholderData: (prev) => prev,
  });
  const [editing, setEditing] = useState<Product | "new" | null>(null);
  const [deleting, setDeleting] = useState<Product | null>(null);
  const refresh = () => { void qc.invalidateQueries({ queryKey: KEY }); };

  const columns: DataColumn<Product>[] = [
    {
      key: "code", header: t("item.upc"), sortKey: "code",
      render: (p) => <span className="ds-mono">{p.code}</span>,
    },
    { key: "name", header: t("common.name"), sortKey: "name", render: (p) => p.name },
    { key: "size", header: t("item.size"), sortKey: "size", render: (p) => p.size || "—" },
    {
      key: "checked", header: t("prod.checked"),
      render: (p) => (p.is_verified
        ? <Pill tone="success">{t("prod.checked")}</Pill> : "—"),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (p) => (
        <RowActions
          title={p.name}
          actions={[{
            label: t("common.delete"), perm: `${PERM}.delete`,
            tone: "danger", onClick: () => setDeleting(p),
          }]}
        />
      ),
    },
  ];

  const add = (
    <Button perm={`${PERM}.create`} onClick={() => setEditing("new")}>
      {t("prod.add")}
    </Button>
  );
  const narrowed = Boolean(filters.params.q || filters.params.checked);
  // Nothing to search in: only what to do first.
  const nothingYet = !narrowed && list.data?.total === 0 && !list.isPlaceholderData;

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Products")} tip={t("prod.tip")} actions={add}
      />
      <Card>
        <DataTable
          toolbar={!nothingYet && (
            <>
              <Field label={t("posTx.search")}>
                <Input
                  type="search" placeholder={t("prod.searchPlaceholder")}
                  value={filters.draft.q ?? filters.params.q}
                  onChange={(e) => filters.debounced("q", e.target.value)}
                />
              </Field>
              <Field label={t("prod.checked")}>
                <Select
                  value={filters.params.checked}
                  onChange={(e) => filters.setParam("checked", e.target.value)}
                >
                  <option value="">{t("pb.all")}</option>
                  <option value="1">{t("prod.checked")}</option>
                  <option value="0">{t("prod.notChecked")}</option>
                </Select>
              </Field>
            </>
          )}
          columns={columns}
          rows={list.data?.rows}
          rowKey={(p) => p.id}
          onRowClick={canDo(`${PERM}.update`) ? setEditing : undefined}
          rowLabel={(p) => t("pb.editRow", { name: p.name })}
          isLoading={list.isLoading}
          isError={list.isError}
          error={list.error}
          errorMessage={t("prod.loadFailed")}
          onRetry={() => { void list.refetch(); }}
          emptyTitle={t(narrowed ? "prod.noMatch" : "prod.none")}
          emptyBody={t(narrowed ? "pb.noMatchBody" : "prod.noneBody")}
          emptyCta={!narrowed && add}
          sort={filters.sort}
          page={list.data && {
            page: list.data.page, totalPages: list.data.total_pages,
            total: list.data.total, onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
        />
      </Card>
      {editing && (
        <ProductForm
          existing={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(name) => {
            setEditing(null);
            toast({ message: t("pb.itemSaved", { name }), tone: "success" });
            refresh();
          }}
        />
      )}
      <ConfirmDelete
        item={deleting}
        title={(p) => t("dept.deleteTitle", { name: p.name })}
        message={() => t("prod.deleteBody")}
        run={(p) => api(`${URL}/${p.id}`, { method: "DELETE" })}
        done={(p) => t("dept.deleted", { name: p.name })}
        failed={t("prod.deleteFailed")}
        onDone={refresh}
        onClose={() => setDeleting(null)}
      />
    </PageShell>
  );
}

/** Add or correct one product, in a popup. The UPC is said once:
 *  another UPC is another product. */
function ProductForm({
  existing, onClose, onSaved,
}: {
  existing: Product | null;
  onClose: () => void;
  onSaved: (name: string) => void;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState(existing?.name ?? "");
  const [size, setSize] = useState(existing?.size ?? "");
  const [checked, setChecked] = useState(existing?.is_verified ?? true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = { name: name.trim(), size: size.trim(), is_verified: checked };
    try {
      const res = await api<components["schemas"]["ProductResponse"]>(
        existing ? `${URL}/${existing.id}` : URL,
        existing ? { method: "PUT", json: body }
          : { method: "POST", json: { ...body, code: code.trim() } },
      );
      onSaved(res.product.name);
    } catch (err) {
      setError(apiErrorMessage(err, t("pb.saveFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose}
      title={existing ? t("pb.editRow", { name: existing.name }) : t("prod.addTitle")}
    >
      <form onSubmit={onSubmit} className="ds-form">
        {error && <Alert tone="error">{error}</Alert>}
        {existing ? (
          <p className="ds-muted">{`${t("item.upc")} ${existing.code}`}</p>
        ) : (
          <Field label={t("item.upc")} required hint={t("prod.codeHint")}>
            <Input
              type="text" value={code} required maxLength={30} autoFocus
              onChange={(e) => setCode(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.preventDefault(); // a scanner's
              }}
            />
          </Field>
        )}
        <Field label={t("common.name")} required>
          <Input
            type="text" value={name} required maxLength={160}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label={t("item.size")}>
          <Input
            type="text" value={size} maxLength={40}
            placeholder={t("item.sizeExample")}
            onChange={(e) => setSize(e.target.value)}
          />
        </Field>
        <Checkbox checked={checked} onChange={setChecked}>
          {t("prod.checkedBox")}
        </Checkbox>
        <ModalActions>
          <Button tone="secondary" onClick={onClose}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>
            {existing ? t("common.saveChanges") : t("prod.addTitle")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

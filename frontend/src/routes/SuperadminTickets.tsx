import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  claimTicket, releaseTicket, TICKET_CATEGORIES, TICKET_STATUSES, TICKET_STATUS_TONES,
  ticketCategoryLabel, ticketStatusLabel, updateTicket, useAllTickets, type TicketRow,
} from "../api/support";
import { useSuperadminStores } from "../api/superadmin";
import { canDo } from "../lib/access";
import { getCurrentIdentity } from "../lib/auth";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { TicketThread } from "../components/TicketThread";
import { apiErrorMessage } from "../lib/api";
import {
  Alert, AppLink, Button, Card, DataTable, Field, Input, PageHeader, PageShell,
  Pill, RowActions, Select, useToast, type DataColumn,
} from "../components/ui";
import styles from "./SuperadminTickets.module.css";
import { formatDateTime } from "../lib/datetime";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { t as translate, tn, useT } from "../i18n";
import { navWord } from "../i18n/navWords";


const PRIORITY_TONES: Record<string, "negative" | "warning" | "info" | "neutral"> = {
  P1: "negative",
  P2: "warning",
  P3: "info",
  P4: "neutral",
};

// The platform's ticket queue: the same list as the store's own
// Support page (owner, 2026-12-03: one pattern per job, for every
// role). A DataTable whose row opens the conversation under it
// (`expandedRow`, the shared TicketThread); Claim / Release sit in
// the row's menu, status and priority under the conversation.
// Filters live in the URL; the search box waits 300 ms and two
// characters, like every table search.
export default function SuperadminTickets() {
  const t = useT();
  const filters = useUrlFilterState(
    { q: "", status: "", category: "", store_id: "" },
    { pageSizeKey: "superadmin-tickets" },
  );
  const stores = useSuperadminStores();
  const tickets = useAllTickets({
    q: filters.params.q,
    status: filters.params.status,
    category: filters.params.category,
    store_id: filters.params.store_id,
    page: filters.page,
    perPage: filters.perPage,
  });
  // The ticket whose conversation is open under its row.
  const [openId, setOpenId] = useState<number | null>(null);

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Tickets")}
        subtitle={
          tickets.data
            ? tn(
              filters.params.store_id || filters.params.q ? "saTix.matching" : "saTix.tickets",
              tickets.data.total, fmtNumber,
            )
            : "—"
        }
      />

      <Card>
        <DataTable
          toolbar={(
            <>
              <Input
                type="search"
                aria-label={t("saTix.searchLabel")}
                placeholder={t("saTix.search")}
                value={filters.draft.q ?? filters.params.q}
                onChange={(e) => filters.debounced("q", e.target.value)}
              />
              <Select
                aria-label={t("saTix.store")}
                value={filters.params.store_id}
                onChange={(e) => filters.setParam("store_id", e.target.value)}
              >
                <option value="">{t("saTix.allStores")}</option>
                {(stores.data?.rows ?? []).map((s) => (
                  <option key={s.store_id} value={String(s.store_id)}>{s.name}</option>
                ))}
              </Select>
              <Select
                aria-label={t("common.status")}
                value={filters.params.status}
                onChange={(e) => filters.setParam("status", e.target.value)}
              >
                <option value="">{t("saTix.allStatuses")}</option>
                {TICKET_STATUSES.map((s) => <option key={s.value} value={s.value}>{t(s.label)}</option>)}
              </Select>
              <Select
                aria-label={t("support.colCategory")}
                value={filters.params.category}
                onChange={(e) => filters.setParam("category", e.target.value)}
              >
                <option value="">{t("saTix.allCategories")}</option>
                {TICKET_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{t(c.label)}</option>)}
              </Select>
            </>
          )}
          columns={ticketColumns()}
          rows={tickets.data?.tickets}
          rowKey={(row) => row.id}
          onRowClick={(row) => setOpenId((cur) => (cur === row.id ? null : row.id))}
          rowLabel={(row) => t("support.openTicket", { subject: row.subject })}
          expandedRow={(row) => (row.id === openId ? <TicketPanel ticket={row} /> : null)}
          isLoading={tickets.isLoading}
          isError={tickets.isError}
          error={tickets.error}
          errorMessage={t("support.loadFailed")}
          onRetry={() => { void tickets.refetch(); }}
          emptyTitle={t("saTix.empty")}
          page={tickets.data && {
            page: tickets.data.page,
            totalPages: tickets.data.total_pages,
            total: tickets.data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
        />
      </Card>
    </PageShell>
  );
}

// Built during render so the headings follow a language switch.
function ticketColumns(): DataColumn<TicketRow>[] {
  const t = translate;
  const me = getCurrentIdentity()?.user_id;
  return [
    {
      key: "subject", header: t("support.colSubject"),
      render: (row) => (
        <span className={styles.subjectCell}>
          <strong>{row.subject}</strong>
          {row.unread_count > 0 && (
            <Pill tone="negative" dot>{tn("saTix.new", row.unread_count, fmtNumber)}</Pill>
          )}
        </span>
      ),
    },
    {
      key: "store", header: t("saTix.store"),
      render: (row) => (
        <span className={styles.meta}>
          <AppLink to={`/superadmin/stores/${row.store_id}/drill`} fallback="text">
            {row.store_name || t("saTix.storeNo", { id: row.store_id })}
          </AppLink>
          <span>{row.submitted_by}</span>
        </span>
      ),
    },
    { key: "category", header: t("support.colCategory"), render: (row) => ticketCategoryLabel(row.category) },
    {
      key: "status", header: t("common.status"),
      render: (row) => (
        <Pill tone={TICKET_STATUS_TONES[row.status] ?? "neutral"}>{ticketStatusLabel(row.status)}</Pill>
      ),
    },
    {
      key: "priority", header: t("saTix.priority"),
      render: (row) => (row.priority
        ? <Pill tone={PRIORITY_TONES[row.priority] ?? "neutral"}>{row.priority}</Pill>
        : "—"),
    },
    {
      key: "assigned", header: t("saTix.assigned"),
      render: (row) => {
        if (!row.assigned_to_name) return "—";
        const mine = row.assigned_to_user_id != null && row.assigned_to_user_id === me;
        return <Pill tone={mine ? "success" : "info"}>{mine ? t("saTix.yours") : row.assigned_to_name}</Pill>;
      },
    },
    { key: "created", header: t("support.colCreated"), render: (row) => formatDateTime(row.created_at) },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (row) => <ClaimAction ticket={row} />,
    },
  ];
}

/** Claim = "I'm working this", seen by the whole platform team so
 *  nobody double-handles a ticket. Only while it is free or yours. */
function ClaimAction({ ticket: tk }: { ticket: TicketRow }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const identity = getCurrentIdentity();
  const claimedByMe = tk.assigned_to_user_id != null && tk.assigned_to_user_id === identity?.user_id;
  if (tk.assigned_to_user_id != null && !claimedByMe) return null;

  async function onClaimToggle() {
    setBusy(true);
    try {
      if (claimedByMe) {
        await releaseTicket(tk.id);
        toast({ message: t("saTix.released"), tone: "success" });
      } else {
        await claimTicket(tk.id);
        toast({ message: t("saTix.claimed"), tone: "success" });
      }
      void qc.invalidateQueries({ queryKey: ["tickets"] });
    } catch (err) {
      toast({ message: apiErrorMessage(err, t("saTix.claimFailed")), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <RowActions
      title={tk.subject}
      actions={[{
        label: claimedByMe ? t("saTix.release") : t("saTix.claim"),
        perm: "sa_tickets.update",
        disabled: busy,
        onClick: () => { void onClaimToggle(); },
      }]}
    />
  );
}

/** Under an open row: the conversation, then status and priority for
 *  someone who may work tickets (the support login holds this too). */
function TicketPanel({ ticket: tk }: { ticket: TicketRow }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [newStatus, setNewStatus] = useState(tk.status);
  const [newPriority, setNewPriority] = useState(tk.priority || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canWork = canDo("sa_tickets.update");
  const unchanged = newStatus === tk.status && (newPriority || "") === (tk.priority || "");

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string> = {};
      if (newStatus !== tk.status) body.status = newStatus;
      if (newPriority && newPriority !== (tk.priority || "")) body.priority = newPriority;
      if (Object.keys(body).length > 0) {
        await updateTicket(tk.id, body);
        void qc.invalidateQueries({ queryKey: ["tickets"] });
        toast({ message: t("saTix.updated"), tone: "success" });
      }
    } catch (err) {
      setError(apiErrorMessage(err, t("saTix.updateFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.panel}>
      {/* Replies live in the thread (staff replies dual-write the
          legacy admin_reply column server-side). */}
      <TicketThread ticket={tk} viewerKind="staff" readOnly={!canWork} />
      {error && <Alert tone="error">{error}</Alert>}
      {canWork && (
        <form onSubmit={onSave} className={styles.formGrid}>
          <Field label={t("common.status")}>
            <Select value={newStatus} onChange={(e) => setNewStatus(e.target.value)}>
              {TICKET_STATUSES.map((s) => (
                <option key={s.value} value={s.value}>{t(s.label)}</option>
              ))}
            </Select>
          </Field>
          <Field label={t("saTix.priority")}>
            <Select value={newPriority} onChange={(e) => setNewPriority(e.target.value)}>
              <option value="">{t("saTix.none")}</option>
              <option value="P1">{t("saTix.p1")}</option>
              <option value="P2">{t("saTix.p2")}</option>
              <option value="P3">{t("saTix.p3")}</option>
              <option value="P4">{t("saTix.p4")}</option>
            </Select>
          </Field>
          <div className={styles.formActions}>
            <Button type="submit" tone="secondary" busy={busy} disabled={busy || unchanged}>
              {busy ? t("common.saving") : t("saTix.updateStatus")}
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}

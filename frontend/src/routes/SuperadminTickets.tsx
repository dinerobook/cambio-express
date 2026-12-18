import { useState } from "react";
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
  Pill, RowActions, Select, useToast, type DataColumn, type RowActionItem,
} from "../components/ui";
import styles from "./SuperadminTickets.module.css";
import { formatDateTime } from "../lib/datetime";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { t as translate, tn, useT, type MessageKey } from "../i18n";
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
          // A ticket opens to its conversation under the row.
          expandable={{
            label: (row) => t("support.openTicket", { subject: row.subject }),
            render: (row) => <TicketPanel ticket={row} />,
          }}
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
 *  nobody double-handles a ticket. Claim while it is free (never a
 *  closed one), Release while it is yours; someone else's claim can
 *  be taken over or released by the superadmin and staff given the
 *  "Take over" switch (`sa_ticket_takeover`), as the server allows. */
function ClaimAction({ ticket: tk }: { ticket: TicketRow }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const identity = getCurrentIdentity();
  const claimed = tk.assigned_to_user_id != null;
  const claimedByMe = claimed && tk.assigned_to_user_id === identity?.user_id;
  const closed = tk.status === "closed";

  async function run(fn: (id: number) => Promise<unknown>, done: string) {
    setBusy(true);
    try {
      await fn(tk.id);
      toast({ message: done, tone: "success" });
      void qc.invalidateQueries({ queryKey: ["tickets"] });
    } catch (err) {
      toast({ message: apiErrorMessage(err, t("saTix.claimFailed")), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  const actions: RowActionItem[] = [];
  if (!claimed && !closed) {
    actions.push({
      label: t("saTix.claim"), perm: "sa_tickets.update", disabled: busy,
      onClick: () => { void run(claimTicket, t("saTix.claimed")); },
    });
  } else if (claimedByMe) {
    actions.push({
      label: t("saTix.release"), perm: "sa_tickets.update", disabled: busy,
      onClick: () => { void run(releaseTicket, t("saTix.released")); },
    });
  } else if (claimed) {
    if (!closed) {
      actions.push({
        label: t("saTix.takeOver"), perm: "sa_ticket_takeover.update", disabled: busy,
        onClick: () => { void run(claimTicket, t("saTix.claimed")); },
      });
    }
    actions.push({
      label: t("saTix.release"), perm: "sa_ticket_takeover.update", disabled: busy,
      onClick: () => { void run(releaseTicket, t("saTix.released")); },
    });
  }
  if (actions.length === 0) return null;
  return <RowActions title={tk.subject} actions={actions} />;
}

/** The one-click status changes a ticket offers where it stands. A
 *  closed ticket has none here: its conversation offers "Reopen
 *  ticket" in place of the reply box. */
function statusMoves(status: string): { to: string; label: MessageKey }[] {
  if (status === "closed") return [];
  if (status === "resolved") {
    return [
      { to: "open", label: "saTix.reopen" },
      { to: "closed", label: "saTix.closeTicket" },
    ];
  }
  return [
    { to: "resolved", label: "saTix.markResolved" },
    { to: "closed", label: "saTix.closeTicket" },
  ];
}

/** Under an open row: the conversation, then one-click status
 *  buttons and the priority (saved when picked) for someone who may
 *  work tickets. Both read the ticket as the server last sent it, so
 *  a store's reopen is never undone by a stale form. */
function TicketPanel({ ticket: tk }: { ticket: TicketRow }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canWork = canDo("sa_tickets.update");

  async function save(body: { status?: string; priority?: string }) {
    setBusy(true);
    setError(null);
    try {
      await updateTicket(tk.id, body);
      void qc.invalidateQueries({ queryKey: ["tickets"] });
      toast({ message: t("saTix.updated"), tone: "success" });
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
        <div className={styles.formGrid}>
          <Field label={t("saTix.priority")}>
            <Select
              value={tk.priority ?? ""}
              disabled={busy}
              onChange={(e) => { void save({ priority: e.target.value }); }}
            >
              <option value="">{t("saTix.none")}</option>
              <option value="P1">{t("saTix.p1")}</option>
              <option value="P2">{t("saTix.p2")}</option>
              <option value="P3">{t("saTix.p3")}</option>
              <option value="P4">{t("saTix.p4")}</option>
            </Select>
          </Field>
          <div className={styles.formActions}>
            {statusMoves(tk.status).map((m) => (
              <Button
                key={m.to} type="button" tone="secondary" busy={busy} disabled={busy}
                onClick={() => { void save({ status: m.to }); }}
              >
                {t(m.label)}
              </Button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

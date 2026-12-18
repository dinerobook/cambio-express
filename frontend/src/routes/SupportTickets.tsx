import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  createTicket, TICKET_CATEGORIES, TICKET_STATUSES, TICKET_STATUS_TONES, ticketCategoryLabel,
  ticketStatusLabel, useMyTickets, type TicketRow,
} from "../api/support";
import { TicketThread } from "../components/TicketThread";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert, Button, Card, type DataColumn, DataTable, Field, Input, Modal,
  ModalActions, PageHeader, PageShell, Pill, Select, Textarea, useToast,
} from "../components/ui";
import styles from "./SupportTickets.module.css";
import { formatDateTime } from "../lib/datetime";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, tn, useT } from "../i18n";

// Built during render so the headings follow a language switch.
const columns = (): DataColumn<TicketRow>[] => [
  {
    key: "subject", header: t("support.colSubject"),
    render: (t) => (t.unread_count > 0 ? (
      <span className={styles.unreadSubject}>
        {t.subject}
        <span
          className={styles.unreadBadge}
          title={tn("support.newReplies", t.unread_count)}
        >
          {t.unread_count}
        </span>
      </span>
    ) : t.subject),
  },
  {
    key: "category", header: t("support.colCategory"),
    render: (row) => ticketCategoryLabel(row.category),
  },
  {
    key: "status", header: t("common.status"),
    render: (row) => (
      <Pill tone={TICKET_STATUS_TONES[row.status] ?? "neutral"}>
        {ticketStatusLabel(row.status)}
      </Pill>
    ),
  },
  { key: "created", header: t("support.colCreated"), render: (row) => formatDateTime(row.created_at) },
];

export default function SupportTickets() {
  const identity = getCurrentIdentity();
  if (identity?.role === "superadmin") {
    return <Navigate to="/superadmin/tickets" replace />;
  }
  return <SupportTicketsInner />;
}

function SupportTicketsInner() {
  useT(); // re-render on a language switch
  // Live search (300 ms, 2 characters) and a status filter, in the
  // URL like every list (root invariant 14).
  const filters = useUrlFilterState(
    { q: "", status: "" }, { pageSizeKey: "support-tickets" },
  );
  const tickets = useMyTickets({
    page: filters.page, perPage: filters.perPage,
    q: filters.params.q, status: filters.params.status,
  });
  const filtered = filters.params.q.trim().length >= 2 || filters.params.status !== "";
  const qc = useQueryClient();
  const toast = useToast();
  const [showForm, setShowForm] = useState(false);
  const [category, setCategory] = useState("question");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!subject.trim() || !body.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await createTicket({ category, subject: subject.trim(), body: body.trim() });
      setSubject("");
      setBody("");
      setShowForm(false);
      toast({
        message: t("support.submitted"),
        tone: "success",
      });
      void qc.invalidateQueries({ queryKey: ["tickets"] });
    } catch (err) {
      setError(apiErrorMessage(err, t("support.submitFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell maxWidth="56rem">
      <PageCrumbs />
      <PageHeader
        title={t("ticket.support")}
        subtitle={t("support.subtitle")}
        actions={
          <Button
            size="sm" perm="support_tickets.create"
            onClick={() => { setShowForm(true); setError(null); }}
          >
            {t("support.newTicket")}
          </Button>
        }
      />

      {/* A popup on this page (UI-STANDARDS §2 "Popup or page"). Closing
          it keeps what was typed, so a slip of the mouse loses nothing. */}
      {showForm && (
        <Modal
          open onClose={() => setShowForm(false)} title={t("support.formTitle")}
          size="lg" disabled={busy}
        >
            <form onSubmit={onSubmit} className="ds-form">
              {error && <Alert tone="error">{error}</Alert>}
              <div className={styles.formGrid}>
                <Field label={t("support.colCategory")}>
                  <Select value={category} onChange={(e) => setCategory(e.target.value)}>
                    {TICKET_CATEGORIES.map((c) => (
                      <option key={c.value} value={c.value}>{t(c.label)}</option>
                    ))}
                  </Select>
                </Field>
                <Field label={t("support.colSubject")}>
                  <Input
                    type="text"
                    value={subject}
                    onChange={(e) => setSubject(e.target.value)}
                    placeholder={t("support.subjectPlaceholder")}
                    maxLength={200}
                    required
                  />
                </Field>
              </div>
              <Field label={t("support.description")}>
                <Textarea
                  value={body}
                  onChange={(e) => setBody(e.target.value)}
                  placeholder={t("support.descriptionPlaceholder")}
                  rows={5}
                  maxLength={5000}
                  required
                />
              </Field>
              <ModalActions>
                <Button tone="secondary" type="button" onClick={() => setShowForm(false)} disabled={busy}>
                  {t("common.cancel")}
                </Button>
                <Button type="submit" busy={busy} disabled={busy || !subject.trim() || !body.trim()}>
                  {busy ? t("support.submitting") : t("support.submit")}
                </Button>
              </ModalActions>
            </form>
        </Modal>
      )}

      <Card>
          <DataTable
            toolbar={(
              <>
                <Input
                  type="search"
                  aria-label={t("support.searchLabel")}
                  placeholder={t("support.search")}
                  value={filters.draft.q ?? filters.params.q}
                  onChange={(e) => filters.debounced("q", e.target.value)}
                />
                <Select
                  aria-label={t("common.status")}
                  value={filters.params.status}
                  onChange={(e) => filters.setParam("status", e.target.value)}
                >
                  <option value="">{t("saTix.allStatuses")}</option>
                  {TICKET_STATUSES.map((s) => (
                    <option key={s.value} value={s.value}>{t(s.label)}</option>
                  ))}
                </Select>
              </>
            )}
            columns={columns()}
            rows={tickets.data?.tickets}
            rowKey={(row) => row.id}
            // A ticket opens to its conversation under the row.
            expandable={{
              label: (row) => t("support.openTicket", { subject: row.subject }),
              render: (row) => (
                <TicketThread
                  ticket={row} viewerKind="user"
                  readOnly={!canDo("support_tickets.create")}
                />
              ),
            }}
            isLoading={tickets.isLoading}
            isError={tickets.isError}
            error={tickets.error}
            errorMessage={t("support.loadFailed")}
            onRetry={() => { void tickets.refetch(); }}
            emptyTitle={filtered ? t("support.noMatch") : t("support.emptyTitle")}
            emptyBody={filtered ? undefined : t("support.emptyBody")}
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

import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  markTicketRead, postTicketMessage, reopenTicket, useTicketMessages,
  type TicketRow,
} from "../api/support";
import { apiErrorMessage } from "../lib/api";
import { Alert, Button, Loading, Textarea } from "./ui";
import styles from "./TicketThread.module.css";
import { formatDateTime } from "../lib/datetime";
import { useT } from "../i18n";

/** Chat-style conversation thread for one support ticket, shared by
 *  the store-side Support page and the superadmin ticket queue.
 *
 *  - The original ticket body renders as the first bubble.
 *  - Replies are allowed while the ticket is open / in progress /
 *    resolved; a CLOSED ticket swaps the reply box for a single
 *    "Reopen ticket" button.
 *  - `viewerKind` decides which bubbles read as "mine" (right,
 *    accent): "user" on the store side, "staff" on the platform side.
 */
export function TicketThread({
  ticket, viewerKind, readOnly = false,
}: {
  ticket: TicketRow;
  viewerKind: "user" | "staff";
  /** Show the conversation only: no reply box, no "Reopen" (a
   *  platform login that may see tickets but not answer them). */
  readOnly?: boolean;
}) {
  const t = useT();
  const qc = useQueryClient();
  const thread = useTicketMessages(ticket.id, true);

  // Once the thread is on screen, mark it read for this side (a POST:
  // reading it changes nothing on the server, invariant 17), then
  // refresh the badge + list counts. Only someone who may reply does:
  // a view-only reader must not clear the count for the people who
  // answer. Each new load of the thread (a reply arrived) marks it
  // again. Targeted keys only — invalidating the ["tickets"] prefix
  // here would refetch this very thread and loop.
  const loadedAt = thread.isSuccess ? thread.dataUpdatedAt : 0;
  const ticketId = ticket.id;
  useEffect(() => {
    if (!loadedAt || readOnly) return;
    let live = true;
    markTicketRead(ticketId).then(() => {
      if (!live) return;
      void qc.invalidateQueries({ queryKey: ["tickets", "unread"] });
      void qc.invalidateQueries({ queryKey: ["tickets", "mine"] });
      void qc.invalidateQueries({ queryKey: ["tickets", "all"] });
    }).catch(() => { /* the badge stays; nothing for the reader to do */ });
    return () => { live = false; };
  }, [loadedAt, readOnly, ticketId, qc]);

  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const closed = ticket.status === "closed";

  async function refresh() {
    // Prefix-matches the list, detail, and thread queries.
    await qc.invalidateQueries({ queryKey: ["tickets"] });
  }

  async function onSend() {
    const text = draft.trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    try {
      await postTicketMessage(ticket.id, text);
      setDraft("");
      await refresh();
    } catch (err) {
      setError(
        apiErrorMessage(err, t("ticket.sendFailed")),
      );
    } finally {
      setBusy(false);
    }
  }

  async function onReopen() {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await reopenTicket(ticket.id);
      await refresh();
    } catch (err) {
      setError(
        apiErrorMessage(err, t("ticket.reopenFailed")),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.thread}>
      <Bubble
        mine={viewerKind === "user"}
        author={ticket.submitted_by}
        at={ticket.created_at}
        body={ticket.body}
      />
      {thread.isLoading && <Loading />}
      {(thread.data?.messages ?? []).map((m) => (
        <Bubble
          key={m.id}
          mine={m.author_kind === viewerKind}
          staff={m.author_kind === "staff"}
          author={m.author_name || (m.author_kind === "staff" ? t("ticket.support") : "")}
          at={m.created_at}
          body={m.body}
        />
      ))}

      {error && <Alert tone="error">{error}</Alert>}

      {readOnly ? null : closed ? (
        <div className={styles.reopenRow}>
          <span className={styles.closedNote}>
            {t("ticket.closedNote")}
          </span>
          <Button
            type="button" tone="secondary" size="sm"
            busy={busy} disabled={busy} onClick={onReopen}
          >
            {t("ticket.reopen")}
          </Button>
        </div>
      ) : (
        <div className={styles.replyRow}>
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={t("ticket.replyPlaceholder")}
            rows={2}
            maxLength={5000}
            disabled={busy}
          />
          <Button
            type="button" size="sm"
            busy={busy} disabled={busy || !draft.trim()}
            onClick={onSend}
          >
            {t("ticket.send")}
          </Button>
        </div>
      )}
    </div>
  );
}

function Bubble({
  mine, staff, author, at, body,
}: {
  mine: boolean;
  staff?: boolean;
  author: string;
  at: string;
  body: string;
}) {
  const cls = [
    styles.bubble,
    mine ? styles.bubbleMine : styles.bubbleTheirs,
    staff ? styles.bubbleStaff : "",
  ].filter(Boolean).join(" ");
  return (
    <div className={mine ? styles.rowMine : styles.rowTheirs}>
      <div className={cls}>
        <div className={styles.bubbleMeta}>
          {author || "—"} · {at ? formatDateTime(at) : ""}
        </div>
        <p className={styles.bubbleBody}>{body}</p>
      </div>
    </div>
  );
}

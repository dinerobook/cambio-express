import { useRef, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  ANNOUNCEMENT_LEVEL_TONES,
  broadcastSending,
  createAnnouncement,
  deleteAnnouncement,
  refreshAnnouncements,
  toggleAnnouncement,
  useAnnouncementRecipientCount,
  useAnnouncements,
  type AnnouncementRow,
  type CreateAnnouncementBody,
} from "../api/announcements";
import {
  Alert, Button, Card, Checkbox, ConfirmDialog, Empty, ErrorState, Field,
  Input, Loading, Modal, ModalActions, PageHeader, PageShell, Pill, RowActions,
  SectionTitle, Select, Textarea, DataTable, type DataColumn,
} from "../components/ui";
import { AnnouncementBannerRow } from "../components/AnnouncementBanner";
import { useSuperadminStores } from "../api/superadmin";
import { apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import {
  displayZoneLabel, formatDate, formatDateTime, formatShortDate, parseTimestamp,
  zonedInputToUtcIso,
} from "../lib/datetime";
import styles from "./SuperadminAnnouncements.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { planLabel } from "../api/billing";
import { t as translate, tn, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

// Banner CRUD at /app/superadmin/announcements (Platform →
// Announcements), for the superadmin and staff with
// `sa_announcements`.

const LEVELS: Array<CreateAnnouncementBody["level"]> = [
  "info", "warning", "error", "success",
];

const LEVEL_LABELS: Record<string, MessageKey> = {
  info: "saAnn.lvl.info",
  warning: "saAnn.lvl.warning",
  error: "saAnn.lvl.error",
  success: "saAnn.lvl.success",
};

/** A banner level in the reader's language; one the SPA doesn't
 *  list shows as sent. */
function levelLabel(level: string): string {
  return Object.hasOwn(LEVEL_LABELS, level) ? translate(LEVEL_LABELS[level]) : level;
}

// "Show for": how long the banner stays up from its start, as days
// (`expires_days`; 0 = until someone turns it off).
const SHOW_FOR: { days: number; label: MessageKey }[] = [
  { days: 0, label: "saAnn.showFor.always" },
  { days: 1, label: "saAnn.showFor.day" },
  { days: 7, label: "saAnn.showFor.week" },
  { days: 30, label: "saAnn.showFor.month" },
];

export default function SuperadminAnnouncements() {
  const t = useT();
  const qc = useQueryClient();
  const { data, isLoading, isError, error, refetch } = useAnnouncements();
  const [creating, setCreating] = useState(false);

  if (!canDo("sa_announcements.read")) {
    return (
      <PageShell>
        <PageHeader title={navWord("Announcements")} />
        <Empty>{t("sa.scopeRequired")}</Empty>
      </PageShell>
    );
  }

  function refresh() {
    refreshAnnouncements(qc);
  }

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={navWord("Announcements")}
        subtitle={data ? t("saAnn.onFile", { count: fmtNumber(data.total) }) : "—"}
        actions={(
          <Button perm="sa_announcements.create" onClick={() => setCreating(true)}>
            {t("saAnn.newBanner")}
          </Button>
        )}
      />

      {creating && (
        <CreateForm
          onCreated={() => { setCreating(false); refresh(); }}
          onClose={() => setCreating(false)}
        />
      )}

      <Card>
        <SectionTitle>{t("saAnn.history")}</SectionTitle>
        <p className={styles.helpText}>
          {t("saAnn.help")}
        </p>
        <DataTable
          columns={announcementColumns(refresh)}
          rows={data?.rows}
          rowKey={(r) => r.id}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("saAnn.empty")}
        />
      </Card>
    </PageShell>
  );
}

// A popup on the Announcements page (UI-STANDARDS §2 "Popup or page").
function CreateForm({ onCreated, onClose }: { onCreated: () => void; onClose: () => void }) {
  const t = useT();
  const [message, setMessage] = useState("");
  const [level, setLevel] =
    useState<CreateAnnouncementBody["level"]>("info");
  const [showFor, setShowFor] = useState("0");
  const [broadcast, setBroadcast] = useState(false);
  // The optional schedule, as the `datetime-local` box holds it
  // ("2026-05-15T14:00", the store's clock). Empty = post now.
  const [scheduleLocal, setScheduleLocal] = useState("");
  const [scheduleErr, setScheduleErr] = useState<string | null>(null);
  // Targeting: "all" = global (no target rows), "specific" = the
  // selected store ids. Kept as a Set for O(1) toggle.
  const [targetMode, setTargetMode] = useState<"all" | "specific">("all");
  const [targetIds, setTargetIds] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  // A second click lands before React re-renders the busy button.
  const posting = useRef(false);
  const [err, setErr] = useState<string | null>(null);

  const canEmail = canDo("sa_announce_email.update");
  // The email goes only with a banner posted now: nothing sends a
  // scheduled banner's email later.
  const scheduled = scheduleLocal !== "";
  const emailing = canEmail && broadcast && !scheduled;
  const audience = targetMode === "specific" ? Array.from(targetIds) : [];
  const recipients = useAnnouncementRecipientCount(
    audience, emailing && (targetMode === "all" || audience.length > 0),
  );
  const zone = displayZoneLabel();

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (posting.current) return;
    setErr(null);
    setScheduleErr(null);
    // A "specific" targeting with no store picked is almost certainly
    // a mistake — block it rather than silently posting a global
    // banner or one nobody can see.
    if (targetMode === "specific" && audience.length === 0) {
      setErr(t("saAnn.pickStore"));
      return;
    }
    // A box with only part of a date in it reads as "" — never let
    // that post (and email) at once.
    const box = e.currentTarget instanceof HTMLFormElement
      ? e.currentTarget.elements.namedItem("start_at")
      : null;
    const partial = box instanceof HTMLInputElement && box.validity.badInput;
    const start = zonedInputToUtcIso(scheduleLocal);
    if (partial || (scheduleLocal && !start)) {
      setScheduleErr(t("saAnn.scheduleIncomplete"));
      return;
    }
    if (start && Date.parse(start) <= Date.now()) {
      setScheduleErr(t("saAnn.schedulePast"));
      return;
    }
    posting.current = true;
    setBusy(true);
    try {
      await createAnnouncement({
        message: message.trim(),
        level,
        expires_days: Number(showFor) || 0,
        broadcast: emailing,
        start_at_iso: start,
        target_store_ids: audience,
      });
      onCreated();
    } catch (e) {
      setErr(apiErrorMessage(e, t("saAnn.postFailed")));
    } finally {
      posting.current = false;
      setBusy(false);
    }
  }

  const count = recipients.data?.count;
  const postLabel = busy
    ? t("saAnn.posting")
    : emailing
      ? count != null
        ? tn("saAnn.postAndEmail", count, fmtNumber)
        : t("saAnn.postAndEmailAll")
      : t("saAnn.post");

  return (
    <Modal open onClose={onClose} title={t("saAnn.newBanner")} size="lg" disabled={busy}>
      <form onSubmit={onSubmit} className="ds-form">
        <Field label={t("saAnn.message")}>
          <Textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder={t("saAnn.messagePlaceholder")}
            rows={2}
            required
            style={{ minHeight: "3.5rem" }}
          />
        </Field>
        <div className={styles.fieldGrid}>
          <Field label={t("saAnn.level")}>
            <Select
              value={level}
              onChange={(e) =>
                setLevel(e.target.value as CreateAnnouncementBody["level"])
              }
            >
              {LEVELS.map((l) => (
                <option key={l} value={l}>{levelLabel(l)}</option>
              ))}
            </Select>
          </Field>
          <Field label={t("saAnn.showFor")}>
            <Select value={showFor} onChange={(e) => setShowFor(e.target.value)}>
              {SHOW_FOR.map((o) => (
                <option key={o.days} value={String(o.days)}>{t(o.label)}</option>
              ))}
            </Select>
          </Field>
          <Field
            label={t("saAnn.schedule")}
            hint={zone ? t("saAnn.scheduleHintZone", { zone }) : t("saAnn.scheduleHint")}
            error={scheduleErr ?? undefined}
          >
            <Input
              name="start_at"
              type="datetime-local"
              value={scheduleLocal}
              onChange={(e) => { setScheduleLocal(e.target.value); setScheduleErr(null); }}
            />
          </Field>
        </div>
        <Field label={t("saAnn.audience")}>
          <div className={styles.targetModes}>
            <label className={styles.targetMode}>
              <input
                type="radio" name="targetMode" checked={targetMode === "all"}
                onChange={() => setTargetMode("all")}
              />
              <span>{t("saAnn.allStores")}</span>
            </label>
            <label className={styles.targetMode}>
              <input
                type="radio" name="targetMode" checked={targetMode === "specific"}
                onChange={() => setTargetMode("specific")}
              />
              <span>{t("saAnn.specific")}</span>
            </label>
          </div>
          {targetMode === "specific" && (
            <StorePicker selected={targetIds} onChange={setTargetIds} />
          )}
        </Field>
        {canEmail && (
          <Field
            label={t("saAnn.emailBlast")}
            hint={scheduled ? t("saAnn.emailOnlyNow") : undefined}
          >
            <Checkbox
              checked={broadcast && !scheduled}
              onChange={setBroadcast}
              disabled={scheduled || busy}
            >
              {t("saAnn.alsoEmail")}
            </Checkbox>
          </Field>
        )}
        <Field label={t("saAnn.preview")} hint={t("saAnn.previewHint")}>
          <AnnouncementBannerRow
            row={{ message: message.trim() || t("saAnn.previewEmpty"), level }}
          />
        </Field>
        {err && <Alert tone="error">{err}</Alert>}
        <ModalActions>
          <Button tone="secondary" type="button" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button
            type="submit"
            tone="primary"
            busy={busy}
            disabled={busy || !message.trim()}
          >
            {postLabel}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

function StorePicker({
  selected, onChange,
}: {
  selected: Set<number>;
  onChange: (next: Set<number>) => void;
}) {
  const t = useT();
  const { data, isLoading, isError, refetch } = useSuperadminStores();
  const [filter, setFilter] = useState("");

  const stores = data?.rows ?? [];
  const needle = filter.trim().toLowerCase();
  const shown = needle
    ? stores.filter(
        (s) =>
          s.name.toLowerCase().includes(needle) ||
          s.slug.toLowerCase().includes(needle),
      )
    : stores;

  function toggle(id: number) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onChange(next);
  }

  if (isLoading) return <Loading />;
  if (isError) {
    return (
      <ErrorState
        message={t("saAnn.storesFailed")}
        onRetry={() => { void refetch(); }}
      />
    );
  }

  return (
    <div className={styles.storePicker}>
      <Input
        type="search"
        placeholder={t("saAnn.filterStores")}
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      />
      <div className={styles.storeList}>
        {shown.length === 0 ? (
          <span className={styles.helpText}>{t("saAnn.noMatch")}</span>
        ) : (
          shown.map((s) => (
            <Checkbox
              key={s.store_id}
              checked={selected.has(s.store_id)}
              onChange={() => toggle(s.store_id)}
              style={{ alignItems: "center", width: "100%" }}
            >
              {s.name}{" "}
              <Pill tone="neutral">{planLabel(s.plan)}</Pill>
            </Checkbox>
          ))
        )}
      </div>
      <div className={styles.pickerMeta}>
        <span>{tn("saStores.selected", selected.size, fmtNumber)}</span>
        {selected.size > 0 && (
          <button
            type="button" className={styles.linkBtn}
            onClick={() => onChange(new Set())}
          >
            {t("saStores.clear")}
          </button>
        )}
      </div>
    </div>
  );
}

/** The history list as the kit ``<DataTable>``. */
function announcementColumns(onChanged: () => void): DataColumn<AnnouncementRow>[] {
  const t = translate;
  return [
    {
      key: "message", header: t("saAnn.message"),
      render: (r) => <span className={styles.cellWide}>{r.message}</span>,
    },
    {
      key: "level", header: t("saAnn.level"),
      render: (r) => (
        <Pill tone={ANNOUNCEMENT_LEVEL_TONES[r.level] ?? "neutral"}>{levelLabel(r.level)}</Pill>
      ),
    },
    { key: "status", header: t("common.status"), render: (r) => <StatusCell row={r} /> },
    { key: "audience", header: t("saAnn.audience"), render: (r) => <AudienceCell row={r} /> },
    {
      key: "posted", header: t("saAnn.colPosted"),
      render: (r) => <span className={styles.dateCell}>{formatDate(r.created_at)}</span>,
    },
    {
      key: "expires", header: t("saAnn.colExpires"),
      render: (r) => (r.expires_at
        ? <span className={styles.dateCell}>{formatDate(r.expires_at)}</span>
        : <span className="ds-muted">{t("saAnn.untilOff")}</span>),
    },
    { key: "broadcast", header: t("saAnn.colBroadcast"), render: (r) => <BroadcastCell row={r} /> },
    {
      key: "actions", header: "", label: "",
      render: (r) => <ActionsCell row={r} onChanged={onChanged} />,
    },
  ];
}

function StatusCell({ row }: { row: AnnouncementRow }) {
  const t = useT();
  if (row.is_visible) return <Pill tone="accent">{t("saAnn.live")}</Pill>;
  if (!row.is_active) return <Pill tone="neutral">{t("saAnn.disabled")}</Pill>;
  if (isScheduledForFuture(row.starts_at)) {
    return (
      <Pill tone="info">
        {t("saAnn.scheduled", { when: formatScheduleHint(row.starts_at) })}
      </Pill>
    );
  }
  return <Pill tone="warning">{t("saAnn.expired")}</Pill>;
}

function ActionsCell({ row, onChanged }: { row: AnnouncementRow; onChanged: () => void }) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // A refused delete keeps its dialog open, so its error shows there.
  const [deleteErr, setDeleteErr] = useState<string | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  async function onToggle() {
    setErr(null); setBusy(true);
    try {
      await toggleAnnouncement(row.id, !row.is_active);
      onChanged();
    } catch (e) {
      setErr(apiErrorMessage(e, t("saAnn.toggleFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function doDelete() {
    setDeleteErr(null); setBusy(true);
    try {
      await deleteAnnouncement(row.id);
      onChanged();
      setConfirmingDelete(false);
    } catch (e) {
      setDeleteErr(apiErrorMessage(e, t("saAnn.deleteFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <RowActions
        title={row.message}
        actions={[
          {
            label: row.is_active ? t("saAnn.disable") : t("saAnn.enable"),
            perm: "sa_announcements.update",
            onClick: () => { void onToggle(); },
            disabled: busy,
          },
          {
            label: t("common.delete"), tone: "danger",
            perm: "sa_announcements.delete",
            onClick: () => setConfirmingDelete(true),
            disabled: busy,
          },
        ]}
      />
      {err && <span className={styles.rowError}>{err}</span>}
      <ConfirmDialog
        open={confirmingDelete}
        title={t("saAnn.deleteTitle")}
        message={t("saAnn.deleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        error={deleteErr}
        onConfirm={() => { void doDelete(); }}
        onCancel={() => { setConfirmingDelete(false); setDeleteErr(null); }}
      />
    </>
  );
}

// True when `starts_at` is a parseable future date — drives the
// "scheduled" status pill on each table row.
function isScheduledForFuture(iso: string): boolean {
  const d = parseTimestamp(iso);
  return d != null && d.getTime() > Date.now();
}

// Short, human-readable hint for when the schedule will fire,
// rendered inside the scheduled status pill.
function formatScheduleHint(iso: string): string {
  if (!iso) return "";
  const d = parseTimestamp(iso);
  if (!d) return iso;
  const diffMs = d.getTime() - Date.now();
  const diffH = Math.round(diffMs / 3_600_000);
  if (diffH < 24) return translate("saAnn.inHours", { count: fmtNumber(diffH) });
  return formatDateTime(iso);
}


// Audience cell: "All stores" for a global announcement (no
// targeting rows) or an "N stores" pill listing the target store
// names underneath. Targeting was added in PR B — pre-targeting
// rows come back with an empty list and render as global.
function AudienceCell({ row }: { row: AnnouncementRow }) {
  const t = useT();
  const names = row.target_store_names ?? [];
  if (names.length === 0) {
    return <Pill tone="neutral">{t("saAnn.allStores")}</Pill>;
  }
  return (
    <div>
      <Pill tone="info">
        {tn("saStores.stores", names.length, fmtNumber)}
      </Pill>
      <div className={styles.audienceNames}>
        {names.slice(0, 3).join(", ")}
        {names.length > 3 ? ` ${t("saAnn.more", { count: fmtNumber(names.length - 3) })}` : ""}
      </div>
    </div>
  );
}

// The email's state, from what the send run wrote (audit A3: only
// emails that really went out count):
//   not asked for          → "—"
//   just posted, running   → "Sending…"
//   finished, N of M sent  → "Sent to N of M" / "Not sent: 0 of M" /
//                            "No one to email" (M = 0)
//   sent before the counts were kept → "Sent · date"
//   asked for, never ran   → "Not sent"
function BroadcastCell({ row }: { row: AnnouncementRow }) {
  const t = useT();
  if (!row.broadcast_requested) {
    return <span className="ds-muted">—</span>;
  }
  if (broadcastSending(row)) {
    return <Pill tone="warning">{t("saAnn.pending")}</Pill>;
  }
  const sent = row.broadcast_sent_count;
  const total = row.broadcast_recipient_count;
  if (sent != null && total != null) {
    if (total === 0) return <Pill tone="neutral">{t("saAnn.noRecipients")}</Pill>;
    if (sent === 0) {
      return (
        <Pill tone="negative">
          {t("saAnn.notSentOf", { total: fmtNumber(total) })}
        </Pill>
      );
    }
    return (
      <Pill tone="accent">
        {t("saAnn.sentOf", { sent: fmtNumber(sent), total: fmtNumber(total) })}
      </Pill>
    );
  }
  if (row.broadcast_sent_at) {
    const stamp = formatShortDate(row.broadcast_sent_at);
    return <Pill tone="accent">{t("saAnn.sent", { date: stamp })}</Pill>;
  }
  return <Pill tone="negative">{t("saAnn.notSent")}</Pill>;
}

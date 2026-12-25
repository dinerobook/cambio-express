import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  PACK_STATUS_TONES, activateLotteryPack, createLotteryGame, receiveLotteryPack,
  recordLotteryCount, reopenLotteryPack, returnLotteryPack, settleLotteryPack,
  updateLotteryGame, updateLotteryPack, useLotteryDay, useLotteryGames, useLotteryPacks,
  type LotteryDayRow, type LotteryGame, type LotteryPack,
} from "../api/lottery";
import { apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { activeUnsavedMessage, useUnsavedGuard } from "../lib/useUnsavedGuard";
import { fmtMoney2 } from "../lib/formatters";
import {
  Alert, Button, Card, Checkbox, ConfirmDialog, DataTable, DateInput, EmptyState,
  ErrorState, Field, FormActions, InfoTip, Input, KpiCard, KpiGrid, Loading, Modal,
  ModalActions, MoneyInput, PageHeader, PageShell, Pill, RowActions, Section, Select,
  TabsBar, TabsButton, Table, tdStyle, thStyle, useToast, type DataColumn,
} from "../components/ui";
import styles from "./Lottery.module.css";
import { isIsoDay, todayIso } from "../lib/datetime";
import LotteryDaySheet from "../components/LotteryDaySheet";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

const COUNT_COLUMNS: MessageKey[] = [
  "lot.colBin", "lot.colGame", "lot.colPack", "lot.colPrice", "lot.colPrevious",
  "lot.colClosing", "lot.colSold", "lot.colValue",
];
// A pack status the SPA does not list shows as sent.
const PACK_STATUS_LABELS: Record<string, MessageKey> = {
  received: "lot.status.received",
  active: "lot.status.active",
  settled: "lot.status.settled",
  returned: "lot.status.returned",
};
function packStatusLabel(status: string): string {
  return Object.hasOwn(PACK_STATUS_LABELS, status) ? t(PACK_STATUS_LABELS[status]) : status;
}
/** What closes a pack, and the undo of either. */
type PackEnd = "settle" | "return" | "reopen";
const PACK_END: Record<PackEnd, Record<"title" | "message" | "button" | "done", MessageKey>> = {
  settle: { title: "lot.settleTitle", message: "lot.settleMessage", button: "lot.settle", done: "lot.packSettled" },
  return: { title: "lot.returnTitle", message: "lot.returnMessage", button: "lot.returnToState", done: "lot.packReturned" },
  reopen: { title: "lot.reopenTitle", message: "lot.reopenMessage", button: "lot.reopen", done: "lot.packReopened" },
};
// The Packs list's status filter: the value is what the server's
// `?status=` takes (one status or a comma list); "" = every pack.
const PACK_FILTERS: { value: string; label: MessageKey }[] = [
  { value: "received,active", label: "lot.filter.open" },
  { value: "active", label: "lot.filter.active" },
  { value: "received", label: "lot.filter.received" },
  { value: "settled", label: "lot.filter.settled" },
  { value: "returned", label: "lot.filter.returned" },
  { value: "", label: "lot.filter.all" },
];
const OPEN_PACK = ["received", "active"];

type Tab = "sheet" | "day" | "packs" | "games";

export default function Lottery() {
  useT(); // re-render on a language switch
  // The day sheet (the terminal's receipt) comes first: it is the
  // daily work (owner, 2026-12-15).
  const [tab, setTabNow] = useState<Tab>("sheet");
  const [asked, setAsked] = useState<Tab | null>(null);
  // Another tab takes the form off the screen, and what was typed with it.
  const setTab = (next: Tab) => {
    if (next !== tab && activeUnsavedMessage() !== null) setAsked(next);
    else setTabNow(next);
  };
  return (
    <PageShell maxWidth="64rem">
      <PageCrumbs />
      <PageHeader
        title={
          <>
            {navWord("Lottery")}
            <InfoTip text={t("lot.tip")} />
          </>
        }
      />
      <TabsBar>
        <TabsButton active={tab === "sheet"} onClick={() => setTab("sheet")}>
          {t("lot.tabSheet")}
        </TabsButton>
        <TabsButton active={tab === "day"} onClick={() => setTab("day")}>
          {t("lot.tabDay")}
        </TabsButton>
        <TabsButton active={tab === "packs"} onClick={() => setTab("packs")}>
          {t("lot.tabPacks")}
        </TabsButton>
        <TabsButton active={tab === "games"} onClick={() => setTab("games")}>
          {t("lot.tabGames")}
        </TabsButton>
      </TabsBar>
      {tab === "sheet" && <LotteryDaySheet />}
      {tab === "day" && <DayCloseTab />}
      {tab === "packs" && <PacksTab />}
      {tab === "games" && <GamesTab />}
      <ConfirmDialog
        open={asked !== null}
        title={t("unsaved.title")}
        message={t("unsaved.message")}
        confirmLabel={t("unsaved.leave")}
        cancelLabel={t("unsaved.keepEditing")}
        confirmTone="danger"
        onConfirm={() => { if (asked) setTabNow(asked); setAsked(null); }}
        onCancel={() => setAsked(null)}
      />
    </PageShell>
  );
}

// ── Day close ────────────────────────────────────────────────

/** A typed closing count: a whole number of 0 or more, else null. */
function parseCount(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  return Number.parseInt(text.trim(), 10);
}

function DayCloseTab() {
  useT(); // re-render on a language switch
  const [day, setDay] = useState(todayIso());
  const summary = useLotteryDay(day);
  const qc = useQueryClient();
  const toast = useToast();
  const canCount = canDo("lottery.create");
  // What the person typed and has not saved, by pack, for this day.
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [failures, setFailures] = useState<string[]>([]);

  const data = summary.data;
  const rows = data?.rows ?? [];
  const typed = rows.filter((r) => drafts[r.pack_id] !== undefined);
  const invalid = typed.filter((r) => drafts[r.pack_id].trim() !== "" && parseCount(drafts[r.pack_id]) == null);
  const changed = typed.filter((r) => {
    const n = parseCount(drafts[r.pack_id]);
    return n != null && n !== r.closing_ticket;
  });
  const dirty = changed.length > 0 || invalid.length > 0;
  const guard = useUnsavedGuard(dirty && !busy);

  function pickDay(next: string) {
    // A date box emptied on the way to another day: keep this one.
    if (!isIsoDay(next)) return;
    // Another day would drop the counts typed for this one.
    guard.confirmLeave(() => {
      setDrafts({});
      setFailures([]);
      setDay(next);
    });
  }

  async function saveAll(e: FormEvent) {
    e.preventDefault();
    if (busy || changed.length === 0 || invalid.length > 0) return;
    setBusy(true);
    setFailures([]);
    const failed: string[] = [];
    const saved: number[] = [];
    // One pack at a time: a refused count names its pack and the rest
    // still save.
    for (const r of changed) {
      try {
        await recordLotteryCount(day, {
          pack_id: r.pack_id, closing_ticket: parseCount(drafts[r.pack_id]) as number,
        });
        saved.push(r.pack_id);
      } catch (err) {
        failed.push(t("lot.countFailedFor", {
          pack: r.pack_number, reason: apiErrorMessage(err, t("lot.countFailed")),
        }));
      }
    }
    setDrafts((cur) => {
      const next = { ...cur };
      for (const id of saved) delete next[id];
      return next;
    });
    setFailures(failed);
    setBusy(false);
    if (saved.length > 0) {
      void qc.invalidateQueries({ queryKey: ["lottery", "day"] });
      toast({ message: t("lot.countsSaved"), tone: "success" });
    }
  }

  return (
    <Section
      title={t("lot.tabDay")}
      actions={
        <div className={styles.dayBox}>
          <DateInput
            aria-label={t("lot.countDate")}
            value={day}
            onChange={(e) => pickDay(e.target.value)}
          />
        </div>
      }
    >
      {summary.isLoading && <Loading />}
      {summary.isError && (
        <ErrorState
          message={t("lot.dayFailed")}
          onRetry={() => { void summary.refetch(); }}
        />
      )}
      {data && data.rows.length === 0 && (
        <EmptyState
          title={t("lot.noActive")}
          body={t("lot.noActiveBody")}
        />
      )}
      {data && data.rows.length > 0 && (
        <form onSubmit={(e) => { void saveAll(e); }} className={styles.modalForm}>
          <KpiGrid>
            <KpiCard label={t("lot.ticketsSold")} value={String(data.total_sold)} />
            <KpiCard label={t("lot.total")} value={fmtMoney2(data.total_value)} />
            <KpiCard
              label={t("lot.uncounted")}
              value={String(data.uncounted_active_packs)}
              tone={data.uncounted_active_packs > 0 ? "negative" : "positive"}
            />
          </KpiGrid>
          <Card>
            <Table>
              <thead>
                <tr>
                  {COUNT_COLUMNS.map((h) => (
                    <th key={h} style={thStyle}>{t(h)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {/* Keyed by day AND pack: a pack is counted every day. */}
                {data.rows.map((r) => (
                  <CountRow
                    key={`${data.date}:${r.pack_id}`}
                    row={r}
                    value={drafts[r.pack_id] ?? (r.closing_ticket != null ? String(r.closing_ticket) : "")}
                    disabled={!canCount || busy}
                    onChange={(v) => {
                      setFailures([]);
                      setDrafts((cur) => ({ ...cur, [r.pack_id]: v }));
                    }}
                  />
                ))}
              </tbody>
            </Table>
          </Card>
          {invalid.length > 0 && <Alert tone="warning">{t("lot.countInvalid")}</Alert>}
          {failures.length > 0 && (
            <Alert tone="error">
              {t("lot.countsFailed")}
              <ul className={styles.failures}>
                {failures.map((f) => <li key={f}>{f}</li>)}
              </ul>
            </Alert>
          )}
          {canCount && (
            <FormActions guard={guard}>
              <Button
                tone="secondary" disabled={!dirty || busy}
                onClick={() => { setDrafts({}); setFailures([]); }}
              >
                {t("permEditor.discard")}
              </Button>
              <Button
                type="submit" busy={busy} perm="lottery.create"
                disabled={changed.length === 0 || invalid.length > 0 || busy}
              >
                {t("lot.saveAll")}
              </Button>
            </FormActions>
          )}
        </form>
      )}
    </Section>
  );
}

function CountRow({
  row, value, disabled, onChange,
}: {
  row: LotteryDayRow;
  value: string;
  disabled: boolean;
  onChange: (next: string) => void;
}) {
  useT(); // re-render on a language switch
  const bad = value.trim() !== "" && parseCount(value) == null;
  // What the typed count sells, worked out as it is typed (the
  // server's rule: sold = closing − previous count), so the person
  // sees the sale before pressing Save.
  const typedCount = parseCount(value);
  const shown = typedCount != null && typedCount !== row.closing_ticket
    ? (() => {
      const sold = Math.max(0, typedCount - row.previous_reference);
      return { sold, value: sold * row.ticket_price };
    })()
    : row.counted ? { sold: row.sold, value: row.value } : null;
  return (
    <tr className={row.counted ? "" : styles.uncountedRow}>
      <td style={tdStyle}>{row.bin_number || "—"}</td>
      <td style={tdStyle}>#{row.game_number} {row.game_name}</td>
      <td style={tdStyle}>{row.pack_number}</td>
      <td style={tdStyle}>{fmtMoney2(row.ticket_price)}</td>
      <td style={tdStyle}>{row.previous_reference}</td>
      <td style={tdStyle}>
        <Input
          type="text" inputMode="numeric" value={value}
          aria-label={t("lot.closingFor", { pack: row.pack_number })}
          aria-invalid={bad || undefined}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          className={styles.countInput}
        />
      </td>
      <td style={tdStyle}>{shown ? shown.sold : "—"}</td>
      <td style={tdStyle}>{shown ? fmtMoney2(shown.value) : "—"}</td>
    </tr>
  );
}

// ── Packs ────────────────────────────────────────────────────

function PacksTab() {
  useT(); // re-render on a language switch
  const [statusFilter, setStatusFilter] = useState(PACK_FILTERS[0].value);
  const packs = useLotteryPacks(statusFilter || undefined);
  const games = useLotteryGames();
  const qc = useQueryClient();
  const toast = useToast();
  const canUpdate = canDo("lottery.update");
  // null = closed; otherwise the game to start the popup with.
  const [receiving, setReceiving] = useState<{ gameId: string } | null>(null);
  const [addingGame, setAddingGame] = useState(false);
  const [activating, setActivating] = useState<LotteryPack | null>(null);
  const [editing, setEditing] = useState<LotteryPack | null>(null);
  // Settle and Return to state end a pack's life on the books, so
  // both ask first, with the day it happened. The failure shows
  // inside the dialog.
  const [pending, setPending] =
    useState<{ kind: PackEnd; pack: LotteryPack } | null>(null);
  const [pendingOn, setPendingOn] = useState(todayIso());
  // A pack on sale goes back with its last count.
  const [pendingNext, setPendingNext] = useState("");
  const [pendingBusy, setPendingBusy] = useState(false);
  const [pendingErr, setPendingErr] = useState<string | null>(null);

  const pendingKind: PackEnd = pending?.kind ?? "settle";

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["lottery"] });
  }

  function ask(kind: PackEnd, pack: LotteryPack) {
    setPendingErr(null);
    setPendingOn(todayIso());
    setPendingNext("");
    setPending({ kind, pack });
  }

  async function confirmPending() {
    if (!pending || pendingBusy) return;
    setPendingBusy(true);
    setPendingErr(null);
    try {
      if (pending.kind === "settle") await settleLotteryPack(pending.pack.id, pendingOn);
      else if (pending.kind === "return") {
        await returnLotteryPack(pending.pack.id, pendingOn, parseCount(pendingNext));
      } else await reopenLotteryPack(pending.pack.id);
      toast({
        message: t(PACK_END[pending.kind].done, { pack: pending.pack.pack_number }),
        tone: "success",
      });
      setPending(null);
      refresh();
    } catch (err) {
      setPendingErr(apiErrorMessage(err, t("lot.packFailed")));
    } finally {
      setPendingBusy(false);
    }
  }

  const columns: DataColumn<LotteryPack>[] = [
    { key: "game", header: t("lot.colGame"), render: (p) => `#${p.game_number} ${p.game_name}` },
    { key: "pack", header: t("lot.colPack"), render: (p) => <span className="ds-mono">{p.pack_number}</span> },
    {
      key: "status", header: t("common.status"),
      render: (p) => (
        <Pill tone={PACK_STATUS_TONES[p.status] ?? "neutral"}>{packStatusLabel(p.status)}</Pill>
      ),
    },
    { key: "bin", header: t("lot.colBin"), render: (p) => p.bin_number || "—" },
    { key: "opening", header: t("lot.colOpening"), align: "right", render: (p) => p.opening_ticket },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (p) => (
        <RowActions
          title={t("lot.packTitle", { pack: p.pack_number })}
          actions={[
            {
              label: t("lot.activate"),
              perm: "lottery.update",
              tone: "primary",
              hidden: p.status !== "received",
              onClick: () => setActivating(p),
            },
            {
              label: t("lot.settle"),
              perm: "lottery.update",
              hidden: p.status !== "active",
              onClick: () => ask("settle", p),
            },
            {
              label: t("lot.returnToState"),
              perm: "lottery.update",
              tone: "warning",
              hidden: !OPEN_PACK.includes(p.status),
              onClick: () => ask("return", p),
            },
            {
              label: t("lot.reopen"),
              perm: "lottery.update",
              hidden: OPEN_PACK.includes(p.status),
              onClick: () => ask("reopen", p),
            },
          ]}
        />
      ),
    },
  ];

  return (
    <Section
      title={t("lot.tabPacks")}
      actions={
        <Button size="sm" perm="lottery.update" onClick={() => setReceiving({ gameId: "" })}>
          {t("lot.receive")}
        </Button>
      }
    >
      <Card>
        <DataTable
          columns={columns}
          rows={packs.data?.packs}
          rowKey={(p) => p.id}
          // The row opens the pack (UI-STANDARDS §7 "Opening a row").
          onRowClick={canUpdate ? (p) => setEditing(p) : undefined}
          rowLabel={(p) => t("common.openNamed", { name: t("lot.packTitle", { pack: p.pack_number }) })}
          isLoading={packs.isLoading}
          isError={packs.isError}
          onRetry={() => { void packs.refetch(); }}
          errorMessage={t("lot.packsFailed")}
          emptyTitle={t("lot.noPacks")}
          emptyBody={statusFilter === PACK_FILTERS[0].value ? t("lot.noPacksBody") : t("lot.noPacksFiltered")}
          toolbar={
            <div className={styles.statusFilter}>
              <Select
                aria-label={t("lot.filterStatus")}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                {PACK_FILTERS.map((f) => (
                  <option key={f.value} value={f.value}>{t(f.label)}</option>
                ))}
              </Select>
            </div>
          }
        />
      </Card>
      {receiving && (
        <ReceivePackModal
          games={games.data?.games ?? []}
          initialGameId={receiving.gameId}
          onAddGame={() => { setReceiving(null); setAddingGame(true); }}
          onClose={() => setReceiving(null)}
          onSaved={refresh}
        />
      )}
      {addingGame && (
        <GameModal
          game={null}
          onClose={() => setAddingGame(false)}
          onDone={(g) => {
            setAddingGame(false);
            refresh();
            // Straight back to receiving, the new game picked.
            setReceiving({ gameId: g ? String(g.id) : "" });
          }}
        />
      )}
      {activating && (
        <ActivatePackModal
          pack={activating}
          onClose={() => setActivating(null)}
          onDone={() => { setActivating(null); refresh(); }}
        />
      )}
      {editing && (
        <EditPackModal
          pack={editing}
          onClose={() => setEditing(null)}
          onDone={() => { setEditing(null); refresh(); }}
        />
      )}
      <ConfirmDialog
        open={pending != null}
        title={t(PACK_END[pendingKind].title, { pack: pending?.pack.pack_number ?? "" })}
        message={
          <div className={styles.modalForm}>
            <p className={styles.confirmText}>
              {pendingKind === "reopen" && pending?.pack.activated_on == null
                ? t("lot.reopenReceived") : t(PACK_END[pendingKind].message)}
            </p>
            {pendingKind !== "reopen" && (
              <Field label={pendingKind === "return" ? t("lot.returnedOn") : t("lot.settledOn")}>
                <DateInput value={pendingOn} onChange={(e) => setPendingOn(e.target.value)} />
              </Field>
            )}
            {pending?.kind === "return" && pending.pack.status === "active" && (
              <Field label={t("lot.returnNext")} hint={t("lot.returnNextHint")}>
                <Input
                  type="number" min={0} value={pendingNext}
                  onChange={(e) => setPendingNext(e.target.value)}
                />
              </Field>
            )}
          </div>
        }
        confirmLabel={t(PACK_END[pendingKind].button)}
        confirmTone={pendingKind === "reopen" ? undefined : "danger"}
        busy={pendingBusy}
        error={pendingErr}
        onConfirm={() => { void confirmPending(); }}
        onCancel={() => setPending(null)}
      />
    </Section>
  );
}

/** The bin, opening ticket and on-sale day of a pack going on sale —
 *  shared by Activate and Receive's "Put it on sale now". */
function OnSaleFields({
  bin, opening, on, onBin, onOpening, onOn,
}: {
  bin: string; opening: string; on: string;
  onBin: (v: string) => void; onOpening: (v: string) => void; onOn: (v: string) => void;
}) {
  useT(); // re-render on a language switch
  return (
    <>
      <Field label={t("lot.bin")}>
        <Input
          type="text" value={bin} maxLength={10} placeholder={t("lot.binPlaceholder")}
          onChange={(e) => onBin(e.target.value)}
        />
      </Field>
      <Field label={t("lot.openingTicket")} hint={t("lot.openingHint")}>
        <Input
          type="number" min={0} value={opening}
          onChange={(e) => onOpening(e.target.value)}
        />
      </Field>
      <Field label={t("lot.onSaleFrom")}>
        <DateInput value={on} onChange={(e) => onOn(e.target.value)} />
      </Field>
    </>
  );
}

function ReceivePackModal({
  games, initialGameId, onAddGame, onClose, onSaved,
}: {
  games: LotteryGame[];
  initialGameId: string;
  onAddGame: () => void;
  onClose: () => void;
  onSaved: () => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [gameId, setGameId] = useState(initialGameId);
  const [packNumber, setPackNumber] = useState("");
  const [on, setOn] = useState(todayIso());
  const [putOnSale, setPutOnSale] = useState(false);
  const [bin, setBin] = useState("");
  const [opening, setOpening] = useState("0");
  const [saleOn, setSaleOn] = useState(todayIso());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(another: boolean) {
    if (busy || !gameId || !packNumber.trim()) return;
    setBusy(true);
    setError(null);
    const pack = packNumber.trim();
    try {
      await receiveLotteryPack({
        game_id: Number(gameId), pack_number: pack, received_on: on,
        activate: putOnSale ? {
          activated_on: saleOn,
          opening_ticket: Number.parseInt(opening, 10) || 0,
          bin_number: bin.trim(),
        } : null,
      });
      toast({
        message: putOnSale
          ? t("lot.packReceivedOnSale", { pack })
          : t("lot.packReceived", { pack }),
        tone: "success",
      });
      onSaved();
      if (another) {
        // The next pack of the same delivery: keep the game, the dates
        // and the on-sale choice; a new pack has its own number and bin.
        setPackNumber("");
        setBin("");
        setOpening("0");
      } else {
        onClose();
      }
    } catch (err) {
      setError(apiErrorMessage(err, t("lot.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  if (games.length === 0) {
    return (
      <Modal open onClose={onClose} title={t("lot.receiveTitle")}>
        <EmptyState
          title={t("lot.noGamesToReceive")}
          body={t("lot.noGamesToReceiveBody")}
          cta={
            <Button perm="lottery.update" onClick={onAddGame}>{t("lot.addGame")}</Button>
          }
        />
      </Modal>
    );
  }

  return (
    <Modal open onClose={onClose} title={t("lot.receiveTitle")} disabled={busy}>
      <form
        onSubmit={(e) => { e.preventDefault(); void save(false); }}
        className={styles.modalForm}
      >
        {error && <Alert tone="error">{error}</Alert>}
        <Field label={t("lot.colGame")} required>
          <Select
            value={gameId} required
            onChange={(e) => setGameId(e.target.value)}
          >
            <option value="" disabled>{t("lot.pickGame")}</option>
            {games.map((g) => (
              <option key={g.id} value={g.id}>
                #{g.game_number} {g.name} ({fmtMoney2(g.ticket_price)})
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t("lot.packNumber")} required>
          <Input
            type="text" value={packNumber} required maxLength={40}
            onChange={(e) => setPackNumber(e.target.value)}
          />
        </Field>
        <Field label={t("lot.receivedOn")}>
          <DateInput value={on} onChange={(e) => setOn(e.target.value)} />
        </Field>
        <Checkbox checked={putOnSale} onChange={setPutOnSale}>
          {t("lot.putOnSale")}
        </Checkbox>
        {putOnSale && (
          <OnSaleFields
            bin={bin} opening={opening} on={saleOn}
            onBin={setBin} onOpening={setOpening} onOn={setSaleOn}
          />
        )}
        <ModalActions>
          <Button tone="secondary" type="button" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button
            tone="secondary" type="button" busy={busy}
            disabled={busy || !gameId || !packNumber.trim()}
            onClick={() => { void save(true); }}
          >
            {t("lot.saveAndAnother")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy || !gameId}>
            {t("lot.receiveButton")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

function ActivatePackModal({
  pack, onClose, onDone,
}: {
  pack: LotteryPack;
  onClose: () => void;
  onDone: () => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [bin, setBin] = useState("");
  const [opening, setOpening] = useState("0");
  const [on, setOn] = useState(todayIso());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await activateLotteryPack(pack.id, {
        activated_on: on,
        opening_ticket: Number.parseInt(opening, 10) || 0,
        bin_number: bin.trim(),
      });
      toast({ message: t("lot.packOnSale", { pack: pack.pack_number }), tone: "success" });
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, t("lot.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      disabled={busy}
      title={
        <>
          {t("lot.activateTitle", { pack: pack.pack_number })}
          <InfoTip text={t("lot.activateTip")} />
        </>
      }
    >
      <form onSubmit={onSubmit} className={styles.modalForm}>
        {error && <Alert tone="error">{error}</Alert>}
        <OnSaleFields
          bin={bin} opening={opening} on={on}
          onBin={setBin} onOpening={setOpening} onOn={setOn}
        />
        <ModalActions>
          <Button tone="secondary" type="button" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {t("lot.activate")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

/** A pack's own popup: fix its bin, and the opening ticket of a pack
 *  on sale, until its first day-close count (the server refuses after). */
function EditPackModal({
  pack, onClose, onDone,
}: {
  pack: LotteryPack;
  onClose: () => void;
  onDone: () => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [bin, setBin] = useState(pack.bin_number);
  const [opening, setOpening] = useState(String(pack.opening_ticket));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const closed = !OPEN_PACK.includes(pack.status);
  const locked = closed || pack.counted;
  const onSale = pack.status === "active";

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (locked) return;
    setBusy(true);
    setError(null);
    try {
      await updateLotteryPack(pack.id, {
        bin_number: bin.trim(),
        ...(onSale ? { opening_ticket: Number.parseInt(opening, 10) || 0 } : {}),
      });
      toast({ message: t("lot.packSaved"), tone: "success" });
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, t("lot.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={t("lot.packTitle", { pack: pack.pack_number })}
    >
      <form onSubmit={onSubmit} className={styles.modalForm}>
        {error && <Alert tone="error">{error}</Alert>}
        <p className={styles.confirmText}>
          #{pack.game_number} {pack.game_name} · {packStatusLabel(pack.status)}
        </p>
        {locked && (
          <Alert tone="info">{closed ? t("lot.packClosedHint") : t("lot.packCountedHint")}</Alert>
        )}
        <Field label={t("lot.bin")}>
          <Input
            type="text" value={bin} maxLength={10} disabled={locked}
            placeholder={t("lot.binPlaceholder")}
            onChange={(e) => setBin(e.target.value)}
          />
        </Field>
        {onSale && (
          <Field label={t("lot.openingTicket")} hint={t("lot.openingHint")}>
            <Input
              type="number" min={0} value={opening} disabled={locked}
              onChange={(e) => setOpening(e.target.value)}
            />
          </Field>
        )}
        <ModalActions>
          <Button tone="secondary" type="button" onClick={onClose} disabled={busy}>
            {locked ? t("common.close") : t("common.cancel")}
          </Button>
          {!locked && (
            <Button type="submit" busy={busy} disabled={busy}>
              {t("common.saveChanges")}
            </Button>
          )}
        </ModalActions>
      </form>
    </Modal>
  );
}

// ── Games ────────────────────────────────────────────────────

function GamesTab() {
  useT(); // re-render on a language switch
  const [showInactive, setShowInactive] = useState(false);
  const games = useLotteryGames(showInactive);
  const qc = useQueryClient();
  const toast = useToast();
  const canUpdate = canDo("lottery.update");
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<LotteryGame | null>(null);
  const [deactivating, setDeactivating] = useState<LotteryGame | null>(null);
  const [toggleBusy, setToggleBusy] = useState(false);
  const [toggleErr, setToggleErr] = useState<string | null>(null);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["lottery"] });
  }

  async function setActive(g: LotteryGame, active: boolean) {
    setToggleBusy(true);
    setToggleErr(null);
    try {
      await updateLotteryGame(g.id, { is_active: active });
      toast({
        message: active
          ? t("lot.gameReactivated", { number: g.game_number })
          : t("lot.gameDeactivated", { number: g.game_number }),
        tone: "success",
      });
      setDeactivating(null);
      refresh();
    } catch (err) {
      const msg = apiErrorMessage(err, t("lot.gameFailed"));
      if (active) toast({ message: msg, tone: "error" });
      else setToggleErr(msg);
    } finally {
      setToggleBusy(false);
    }
  }

  const columns: DataColumn<LotteryGame>[] = [
    { key: "number", header: t("lot.colGameNo"), render: (g) => <span className="ds-mono">{g.game_number}</span> },
    { key: "name", header: t("common.name"), render: (g) => g.name },
    { key: "price", header: t("lot.colTicketPrice"), align: "right", render: (g) => fmtMoney2(g.ticket_price) },
    { key: "perPack", header: t("lot.colPerPack"), align: "right", render: (g) => g.tickets_per_pack },
    {
      key: "status", header: t("common.status"),
      render: (g) => (
        <Pill tone={g.is_active ? "accent" : "neutral"}>
          {g.is_active ? t("pb.activeCsv") : t("pb.inactiveCsv")}
        </Pill>
      ),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (g) => (
        <RowActions
          title={t("lot.gameTitle", { number: g.game_number })}
          actions={[{
            label: g.is_active ? t("dept.deactivate") : t("dept.reactivate"),
            perm: "lottery.update",
            tone: g.is_active ? "warning" : "primary",
            onClick: () => {
              if (g.is_active) { setToggleErr(null); setDeactivating(g); }
              else void setActive(g, true);
            },
          }]}
        />
      ),
    },
  ];

  return (
    <Section
      title={t("lot.tabGames")}
      actions={
        <Button size="sm" perm="lottery.update" onClick={() => setAdding(true)}>
          {t("lot.addGame")}
        </Button>
      }
    >
      <Card>
        <DataTable
          columns={columns}
          rows={games.data?.games}
          rowKey={(g) => g.id}
          // The row opens the game (UI-STANDARDS §7 "Opening a row").
          onRowClick={canUpdate ? (g) => setEditing(g) : undefined}
          rowLabel={(g) => t("common.openNamed", { name: t("lot.gameTitle", { number: g.game_number }) })}
          isLoading={games.isLoading}
          isError={games.isError}
          onRetry={() => { void games.refetch(); }}
          errorMessage={t("lot.gamesFailed")}
          emptyTitle={t("lot.noGames")}
          emptyBody={t("lot.noGamesBody")}
          toolbar={
            <Checkbox checked={showInactive} onChange={setShowInactive}>
              {t("dept.showInactive")}
            </Checkbox>
          }
        />
      </Card>
      {adding && (
        <GameModal
          game={null}
          onClose={() => setAdding(false)}
          onDone={() => { setAdding(false); refresh(); }}
        />
      )}
      {editing && (
        <GameModal
          game={editing}
          onClose={() => setEditing(null)}
          onDone={() => { setEditing(null); refresh(); }}
        />
      )}
      <ConfirmDialog
        open={deactivating != null}
        title={t("lot.deactivateTitle", { number: deactivating?.game_number ?? "" })}
        message={t("lot.deactivateMessage")}
        confirmLabel={t("dept.deactivate")}
        confirmTone="danger"
        busy={toggleBusy}
        error={toggleErr}
        onConfirm={() => { if (deactivating) void setActive(deactivating, false); }}
        onCancel={() => setDeactivating(null)}
      />
    </Section>
  );
}

/** Add a game (`game` null) or fix one. Price and pack size lock once a
 *  pack of the game is counted: the counted days are valued with them. */
function GameModal({
  game, onClose, onDone,
}: {
  game: LotteryGame | null;
  onClose: () => void;
  onDone: (saved: LotteryGame | null) => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [gameNumber, setGameNumber] = useState(game?.game_number ?? "");
  const [name, setName] = useState(game?.name ?? "");
  const [price, setPrice] = useState(game?.ticket_price ?? 0);
  const [perPack, setPerPack] = useState(game ? String(game.tickets_per_pack) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const locked = game?.has_counts ?? false;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (game == null) {
        const res = await createLotteryGame({
          game_number: gameNumber.trim(), name: name.trim(),
          ticket_price: price,
          tickets_per_pack: Number.parseInt(perPack, 10) || 0,
        });
        toast({ message: t("lot.gameAdded", { number: gameNumber.trim() }), tone: "success" });
        onDone(res?.game ?? null);
      } else {
        const res = await updateLotteryGame(game.id, {
          name: name.trim(),
          ...(locked && game.ticket_price ? {} : { ticket_price: price }),
          ...(locked ? {} : {
            tickets_per_pack: Number.parseInt(perPack, 10) || 0,
          }),
        });
        toast({ message: t("lot.gameSaved"), tone: "success" });
        onDone(res?.game ?? null);
      }
    } catch (err) {
      setError(apiErrorMessage(err, t("lot.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={game ? t("lot.gameTitle", { number: game.game_number }) : t("lot.addGameTitle")}
    >
      <form onSubmit={onSubmit} className={styles.modalForm}>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label={
            <>
              {t("lot.stateGame")}
              <InfoTip text={t("lot.stateGameTip")} />
            </>
          }
        >
          <Input
            type="text" value={gameNumber} required maxLength={20}
            // The state's number is the game: a new number is a new game.
            disabled={game != null}
            onChange={(e) => setGameNumber(e.target.value)}
          />
        </Field>
        <Field label={t("common.name")}>
          <Input
            type="text" value={name} required maxLength={120}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        {locked && <Alert tone="info">{t("lot.gameCountedHint")}</Alert>}
        <MoneyInput
          label={t("lot.colTicketPrice")} value={price} onChange={setPrice}
          // A game saved without a price takes one even once counted.
          fullWidth required disabled={locked && Boolean(game?.ticket_price)}
        />
        <Field label={t("lot.perPack")}>
          <Input
            type="number" min={1} value={perPack} required disabled={locked}
            onChange={(e) => setPerPack(e.target.value)}
          />
        </Field>
        <ModalActions>
          <Button tone="secondary" type="button" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {game ? t("common.saveChanges") : t("lot.addGameButton")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

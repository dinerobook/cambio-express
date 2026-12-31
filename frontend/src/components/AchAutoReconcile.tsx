import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  ACH_NOT_PULLED, ACH_STATUS_TONES, acceptAchPull, achPartLabel, achStatusLabel,
  achStreamLabel, deleteAchSchedule, runAch, saveAchSchedule,
  unmatchAchPull, useAchPull, useAchSetup,
  type AchPullRow, type AchSchedule, type AchSetup, type AchStream,
} from "../api/batches";
import { ApiError, apiErrorMessage } from "../lib/api";
import { addDaysIso, formatDate, formatDayLabel, todayIso, weekdayNameLong } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { useT, type MessageKey, type Translate } from "../i18n";
import { useChangeAchDays } from "../lib/useChangeAchDays";
import { AchDaysPicker, AchDaysSuggested } from "./AchDays";
import {
  Alert, Button, Checkbox, ConfirmDialog, DateInput,
  ErrorState, Field, Input, Loading, Modal, ModalActions, MoneyInput, Pill,
  Section, Select, Switch, Textarea, useToast,
} from "./ui";
import styles from "./AchAutoReconcile.module.css";

// ACH auto-reconcile's two popups (owner, 2026-12-14;
// api/Modules/Batches/CLAUDE.md; `ach_auto_reconcile` is permanent):
//
//   * AchScheduleModal — a company's calendar, set up once (which bank
//     day takes each sales day, the bank's words, the daily book
//     figures the pull is made of); opened from the company's popup
//     in Settings → Money services;
//   * AchPullModal — one pull (each day's figures, the bank row,
//     Accept / Unmatch / pick another bank row, Change days); opened
//     from Reconcile (a row, or Waiting for the bank) and from the
//     batch it made. Reconcile answers most pulls on the row itself
//     (ReconcileParts `NextStep`).
//
// Nothing here writes the daily book.

const START_BACK_DAYS = 28;

/** Why a pull is not reconciled → what the person reads. */
const REASON_KEYS: Record<string, MessageKey> = {
  not_due: "ach.reasonNotDue",
  no_book: "ach.reasonNoBook",
  no_words: "ach.reasonNoWords",
  amount_off: "ach.reasonAmountOff",
  two_rows: "ach.reasonTwoRows",
  by_hand: "ach.reasonByHand",
};


/** Server refusal codes → the person's words. */
const ERROR_KEYS: Record<string, MessageKey> = {
  note_required: "ach.errNoteRequired",
  bad_bank_row: "ach.errBadBankRow",
  bank_row_taken: "ach.errBankRowTaken",
  already_reconciled: "ach.errAlreadyReconciled",
  not_matched: "ach.errNotMatched",
  unknown_company: "ach.errUnknownCompany",
  bad_pull_days: "ach.errPullDays",
  duplicate: "ach.errDuplicate",
  in_use: "ach.errInUse",
  no_parts: "ach.errNoParts",
  day_taken: "ach.errDayTaken",
  bad_days: "ach.errBadDays",
};

function errorText(err: unknown, t: Translate, fallback: MessageKey): string {
  if (err instanceof ApiError) {
    const code = (err.body as { detail?: { code?: string } } | null)?.detail?.code;
    if (code && Object.hasOwn(ERROR_KEYS, code)) return t(ERROR_KEYS[code]);
  }
  return apiErrorMessage(err, t(fallback));
}

function useRefreshAch() {
  const queryClient = useQueryClient();
  // A pull's match tags its bank row and may put a difference on
  // the Monthly P&L: every screen that shows those reads again.
  return () => Promise.all(["batches", "bank", "monthly"].map((k) =>
    queryClient.invalidateQueries({ queryKey: [k] })));
}

// ── Schedule ───────────────────────────────────────────────

export function AchScheduleModal({
  setup, schedule, company: presetCompany, onClose,
}: {
  setup: AchSetup;
  schedule: AchSchedule | null;
  /** A new schedule's company, when it is opened from that company
   *  (Store settings → Money services). */
  company?: string;
  onClose: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const refresh = useRefreshAch();
  const firstCompany = setup.companies[0] ?? "";
  const [company, setCompany] = useState(schedule?.company ?? presetCompany ?? firstCompany);
  const [stream, setStream] = useState<AchStream>(schedule?.stream ?? "transfers");
  const [pullDays, setPullDays] = useState(schedule?.pull_days ?? "-------");
  const [words, setWords] = useState(schedule?.bank_words ?? "");
  const [parts, setParts] = useState<string[]>(
    schedule?.parts ?? setup.default_parts.transfers ?? []);
  const [tolerance, setTolerance] = useState(schedule?.tolerance ?? 0);
  // Four weeks back, so the last pulls show at once; a pull a typed
  // batch already covers is left alone (never matched twice).
  const [startsOn, setStartsOn] = useState(schedule?.starts_on ?? addDaysIso(todayIso(), -START_BACK_DAYS));
  const [active, setActive] = useState(schedule?.active ?? true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const streamParts = setup.parts.filter((p) => p.stream === stream);

  const setDay = (i: number, value: string) =>
    setPullDays((cur) => cur.slice(0, i) + value + cur.slice(i + 1));

  const changeStream = (next: AchStream) => {
    setStream(next);
    setParts(setup.default_parts[next] ?? []);
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await saveAchSchedule(schedule?.id ?? null, {
        company, stream, pull_days: pullDays, bank_words: words, parts,
        tolerance, starts_on: startsOn, active,
      });
      toast({ message: t("ach.scheduleSaved"), tone: "success" });
      await refresh();
      onClose();
    } catch (ex) {
      setErr(errorText(ex, t, "ach.saveFailed"));
    } finally {
      setBusy(false);
    }
  };

  const onDelete = async () => {
    if (!schedule) return;
    setBusy(true);
    setErr(null);
    try {
      await deleteAchSchedule(schedule.id);
      toast({ message: t("ach.scheduleDeleted"), tone: "success" });
      await refresh();
      onClose();
    } catch (ex) {
      setConfirmDelete(false);
      setErr(errorText(ex, t, "ach.saveFailed"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open size="lg" onClose={onClose} disabled={busy}
      title={schedule ? t("ach.editScheduleTitle", { company: schedule.company }) : t("ach.newScheduleTitle")}
      actions={null}>
      <form className="ds-form" onSubmit={onSubmit}>
        {err && <Alert tone="error">{err}</Alert>}
        <Section title={t("ach.whoSection")}>
          <div className={styles.twoCols}>
            <Field label={t("ach.company")} required>
              <Select value={company} onChange={(e) => setCompany(e.target.value)} required>
                {setup.companies.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
            </Field>
            <Field label={t("ach.stream")} tip={t("ach.streamHint")}>
              <Select value={stream} onChange={(e) => changeStream(e.target.value as AchStream)}>
                <option value="transfers">{achStreamLabel("transfers")}</option>
                <option value="money_orders">{achStreamLabel("money_orders")}</option>
              </Select>
            </Field>
          </div>
        </Section>
        <Section title={t("ach.daysSection")} tip={t("ach.daysHelp")}>
          <div className={styles.dayGrid}>
            {Array.from({ length: 7 }, (_, i) => (
              <Field key={i} label={weekdayNameLong(i)}>
                <Select value={pullDays[i]} onChange={(e) => setDay(i, e.target.value)}
                  aria-label={t("ach.pulledOnLabel", { day: weekdayNameLong(i) })}>
                  <option value={ACH_NOT_PULLED}>{t("ach.notPulled")}</option>
                  {Array.from({ length: 7 }, (_x, d) => (
                    <option key={d} value={String(d)}>{weekdayNameLong(d)}</option>
                  ))}
                </Select>
              </Field>
            ))}
          </div>
        </Section>
        <Section title={t("ach.partsSection")} tip={t("ach.partsHelp")}>
          <div className={styles.parts}>
            {streamParts.map((p) => (
              <Checkbox key={p.key} checked={parts.includes(p.key)}
                onChange={(on) => setParts((cur) => (on
                  ? [...cur, p.key] : cur.filter((x) => x !== p.key)))}>
                {p.sign < 0 ? t("ach.minusPart", { part: achPartLabel(p.key) }) : achPartLabel(p.key)}
              </Checkbox>
            ))}
          </div>
        </Section>
        <Section title={t("ach.bankSection")}>
          <div className={styles.twoCols}>
            <Field label={t("ach.bankWords")} tip={t("ach.bankWordsHint")}>
              <Input value={words} maxLength={60} placeholder={company.toUpperCase()}
                onChange={(e) => setWords(e.target.value)} />
            </Field>
            <Field label={t("ach.tolerance")} tip={t("ach.toleranceHint")}>
              <MoneyInput value={tolerance} onChange={setTolerance} />
            </Field>
            <Field label={t("ach.startsOn")} tip={t("ach.startsOnHint")} required>
              <DateInput value={startsOn} required onChange={(e) => setStartsOn(e.target.value)} />
            </Field>
            <Field label={t("ach.active")}>
              <Switch checked={active} onChange={setActive} aria-label={t("ach.active")} />
            </Field>
          </div>
        </Section>
        <ModalActions>
          {schedule && (
            <Button tone="danger" perm="batches.update" disabled={busy}
              onClick={() => setConfirmDelete(true)}>
              {t("ach.delete")}
            </Button>
          )}
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>{t("ach.save")}</Button>
        </ModalActions>
      </form>
      <ConfirmDialog
        open={confirmDelete}
        title={t("ach.deleteTitle")}
        message={t("ach.deleteMessage")}
        confirmLabel={t("ach.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void onDelete(); }}
        onCancel={() => setConfirmDelete(false)}
      />
    </Modal>
  );
}

// ── One pull ───────────────────────────────────────────────

/** The pull popup when only the pull's key is known (a bank row, a
 *  batch): waits for its detail. */
export function AchPullByKey({ scheduleId, scheduledOn, changeDays, onClose }: {
  scheduleId: number; scheduledOn: string; changeDays?: boolean; onClose: () => void;
}) {
  const detail = useAchPull(scheduleId, scheduledOn);
  if (!detail.data) return null;
  return <AchPullModal row={detail.data.pull} changeDays={changeDays} onClose={onClose} />;
}

export function AchPullModal({ row, changeDays = false, onClose }: {
  row: AchPullRow;
  /** Open on the day ticks. */
  changeDays?: boolean;
  onClose: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const refresh = useRefreshAch();
  const detail = useAchPull(row.schedule_id, row.scheduled_on);
  const [pick, setPick] = useState<number | null>(row.bank_transaction_id ?? null);
  const [note, setNote] = useState("");
  // The difference's P&L line; null = the suggestion (MT commission
  // when the bank took less, nothing when it took more).
  const [plSlug, setPlSlug] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [confirmUnmatch, setConfirmUnmatch] = useState(false);
  const [picking, setPicking] = useState(changeDays);
  const saveDays = useChangeAchDays();
  const setup = useAchSetup();

  const pull = detail.data?.pull ?? row;
  const days = detail.data?.days ?? [];
  const candidates = detail.data?.candidates ?? [];
  const done = pull.status === "reconciled" || pull.status === "accepted";
  // A part no day has money in is left out, and one part alone is the
  // total, so the amounts fit a phone.
  const usedParts = Object.keys(days[0]?.parts ?? {}).filter((k) => days.some((d) => d.parts[k]));
  const partKeys = usedParts.length > 1 ? usedParts : [];
  const picked = candidates.find((c) => c.id === pick);
  const off = picked ? Math.round((picked.amount - pull.expected) * 100) / 100 : 0;
  // An off amount goes on the Monthly P&L (owner, 2026-12-15): an
  // income line when the bank took less (a bonus kept off the pull),
  // an expense line when it took more; a small one either way on
  // "ACH differences", as on Reconcile's own row.
  const small = off !== 0 && Math.abs(off) <= (setup.data?.small_difference ?? 0);
  const plLines = [
    ...(small ? [{ slug: "ach_differences", label: t("pl.line.ach_differences") }] : []),
    ...(off < 0 ? detail.data?.income_lines ?? [] : detail.data?.expense_lines ?? []),
  ];
  const plValue = plSlug ?? (small ? "ach_differences"
    : off < 0 ? detail.data?.suggested_income ?? "" : "");
  const choices = detail.data?.day_choices ?? [];
  const pickingDays = picking && choices.length > 0;
  const suggestion = detail.data?.suggestion ?? null;
  const plLabel = (slug: string) => slug === "ach_differences"
    ? t("pl.line.ach_differences")
    : [...(detail.data?.income_lines ?? []), ...(detail.data?.expense_lines ?? [])]
      .find((l) => l.slug === slug)?.label ?? slug;

  const accept = async () => {
    if (pick == null) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await acceptAchPull({
        schedule_id: pull.schedule_id, scheduled_on: pull.scheduled_on,
        bank_transaction_id: pick, note,
        pl_slug: off !== 0 && plLines.some((l) => l.slug === plValue) ? plValue : "",
      });
      toast({
        message: res.learned_word
          ? t("ach.acceptedLearned", { word: res.learned_word, company: pull.company })
          : t("ach.accepted"),
        tone: "success",
      });
      await refresh();
      onClose();
    } catch (ex) {
      setErr(errorText(ex, t, "ach.saveFailed"));
    } finally {
      setBusy(false);
    }
  };

  const unmatch = async () => {
    setBusy(true);
    setErr(null);
    try {
      await unmatchAchPull({ schedule_id: pull.schedule_id, scheduled_on: pull.scheduled_on });
      toast({ message: t("ach.unmatched"), tone: "success" });
      setConfirmUnmatch(false);
      setPick(null);
      await refresh();
    } catch (ex) {
      setConfirmUnmatch(false);
      setErr(errorText(ex, t, "ach.saveFailed"));
    } finally {
      setBusy(false);
    }
  };

  const choose = async (scheduledOn: string, chosen: string[]) => {
    setBusy(true);
    setErr(null);
    try {
      const now = await saveDays(
        pull.schedule_id, scheduledOn, chosen, pull.scheduled_on);
      // The days are in another pull: this one is not there any more.
      if (now.scheduled_on !== pull.scheduled_on) onClose();
      else setPicking(false);
      await refresh();
    } catch (ex) {
      setErr(errorText(ex, t, "ach.saveFailed"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open size="lg" onClose={onClose} disabled={busy}
      title={t("ach.pullTitle", { company: pull.company, day: formatDate(pull.bank_day) })}
      actions={pickingDays ? undefined : (
        <>
          {pull.bank_transaction_id != null && (
            <Button tone="danger" perm="batches.update" disabled={busy}
              onClick={() => setConfirmUnmatch(true)}>
              {t("ach.unmatch")}
            </Button>
          )}
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("ach.close")}</Button>
          {!done && (
            <Button perm="batches.update" busy={busy} disabled={pick == null}
              onClick={() => { void accept(); }}>
              {t("ach.accept")}
            </Button>
          )}
        </>
      )}>
      {err && <Alert tone="error">{err}</Alert>}
      {detail.isError ? (
        <ErrorState message={apiErrorMessage(detail.error, t("ach.loadFailed"))}
          onRetry={() => { void detail.refetch(); }} />
      ) : detail.isLoading ? <Loading /> : (
        <div className={styles.pull}>
          <div className={styles.statusLine}>
            <Pill tone={ACH_STATUS_TONES[pull.status]}>{achStatusLabel(pull.status)}</Pill>
            <span className="ds-muted">{achStreamLabel(pull.stream)}</span>
          </div>
          {suggestion && !pickingDays && (
            <AchDaysSuggested suggestion={suggestion} busy={busy}
              onUse={() => { void choose(suggestion.scheduled_on, suggestion.days); }} />
          )}
          {detail.data && !suggestion && Object.hasOwn(REASON_KEYS, detail.data.reason) && (
            <Alert tone={detail.data.reason === "by_hand" || detail.data.reason === "not_due" ? "info" : "warning"}>
              {t(REASON_KEYS[detail.data.reason], {
                words: detail.data.words.map((w) => w.toUpperCase()).join(", "),
                first: formatDate(detail.data.window_first),
                last: formatDate(detail.data.window_last),
                amount: fmtMoney2(Math.abs(pull.difference ?? 0)),
              })}
            </Alert>
          )}
          {detail.data?.reason === "no_words" && !suggestion && (
            <AchWordsEditor scheduleId={pull.schedule_id} />
          )}
          {pull.status === "changed" && pull.reconciled_expected != null && (
            <Alert tone="warning">
              {t("ach.changedHelp", { amount: fmtMoney2(pull.reconciled_expected) })}
            </Alert>
          )}
          {pull.note && <p className="ds-muted">{t("ach.noteWas", { note: pull.note })}</p>}
          {pull.pl_slug && pull.pl_amount != null && (
            <p className="ds-muted">
              {t("ach.plWas", { amount: fmtMoney2(pull.pl_amount), line: plLabel(pull.pl_slug) })}
            </p>
          )}
          <Section title={t("ach.daysTitle")} tip={t("ach.daysTip")}
            actions={choices.length > 0 && !picking && (
              <Button size="sm" tone="secondary" perm="batches.update" disabled={busy}
                onClick={() => setPicking(true)}>
                {t("ach.changeDays")}
              </Button>
            )}>
            {pickingDays ? (
              <AchDaysPicker pull={pull} choices={choices} busy={busy}
                bankAmount={picked?.amount ?? pull.bank_amount ?? null}
                onSave={(chosen) => { void choose(pull.scheduled_on, chosen); }}
                onCancel={() => setPicking(false)} />
            ) : (
            <div className="ds-table-scroll">
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th>{t("ach.day")}</th>
                    {partKeys.map((k) => <th key={k} className={styles.num}>{achPartLabel(k)}</th>)}
                    <th className={styles.num}>{t("daily.total")}</th>
                  </tr>
                </thead>
                <tbody>
                  {days.map((d) => (
                    <tr key={d.day}>
                      <td>
                        {formatDayLabel(d.day)}
                        {!d.has_book && <> <Pill tone="warning">{t("ach.noBook")}</Pill></>}
                      </td>
                      {partKeys.map((k) => (
                        <td key={k} className={`${styles.num} ds-mono`}>{fmtMoney2(d.parts[k] ?? 0)}</td>
                      ))}
                      <td className={`${styles.num} ds-mono`}>{fmtMoney2(d.total)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={partKeys.length + 1}><strong>{t("ach.expected")}</strong></td>
                    <td className={`${styles.num} ds-mono`}><strong>{fmtMoney2(pull.expected)}</strong></td>
                  </tr>
                </tfoot>
              </table>
            </div>
            )}
          </Section>
          {!pickingDays && <Section title={t("ach.bankTitle")}>
            {done ? (
              <p>
                {t("ach.bankLinked", {
                  amount: fmtMoney2(pull.bank_amount ?? 0),
                  date: pull.bank_date ? formatDate(pull.bank_date) : "",
                })}
                {pull.bank_description && <span className="ds-muted"> · {pull.bank_description}</span>}
              </p>
            ) : candidates.length === 0 ? (
              <p className="ds-muted">{t("ach.noCandidates")}</p>
            ) : (
              <div className={styles.candidates} role="radiogroup" aria-label={t("ach.bankTitle")}>
                {candidates.map((c) => (
                  <label key={c.id} className={styles.candidate}>
                    <input type="radio" name="ach-bank-row" checked={pick === c.id}
                      onChange={() => { setPick(c.id); setPlSlug(null); }} />
                    <span className="ds-mono">{formatDate(c.date)}</span>
                    <span className="ds-mono">{fmtMoney2(c.amount)}</span>
                    <span className="ds-muted">{c.description}</span>
                  </label>
                ))}
              </div>
            )}
            {!done && picked && off !== 0 && (
              <Field label={t("ach.noteLabel", { amount: fmtMoney2(off) })} required={!plValue}>
                <Textarea value={note} maxLength={255} onChange={(e) => setNote(e.target.value)} />
              </Field>
            )}
            {!done && picked && off !== 0 && (
              <Field label={t("ach.plLine", { amount: fmtMoney2(Math.abs(off)) })}
                tip={t(off < 0 ? "ach.plHintLess" : "ach.plHintMore")}>
                <Select value={plValue} onChange={(e) => setPlSlug(e.target.value)}>
                  <option value="">{t("ach.plNone")}</option>
                  {plLines.map((l) => <option key={l.slug} value={l.slug}>{l.label}</option>)}
                </Select>
              </Field>
            )}
          </Section>}
        </div>
      )}
      <ConfirmDialog
        open={confirmUnmatch}
        title={t("ach.unmatchTitle")}
        message={t("ach.unmatchMessage")}
        confirmLabel={t("ach.unmatch")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void unmatch(); }}
        onCancel={() => setConfirmUnmatch(false)}
      />
    </Modal>
  );
}

/** Change the words a company's debit carries, right in the pull
 *  popup, then check the bank again. */
function AchWordsEditor({ scheduleId }: { scheduleId: number }) {
  const t = useT();
  const toast = useToast();
  const refresh = useRefreshAch();
  const setup = useAchSetup();
  const schedule = setup.data?.schedules.find((s) => s.id === scheduleId);
  const [words, setWords] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!schedule) return null;
  const value = words ?? schedule.bank_words;

  const save = async () => {
    setBusy(true);
    try {
      await saveAchSchedule(schedule.id, {
        company: schedule.company, stream: schedule.stream,
        pull_days: schedule.pull_days, bank_words: value, parts: schedule.parts,
        tolerance: schedule.tolerance, starts_on: schedule.starts_on,
        active: schedule.active,
      });
      const res = await runAch();
      toast({
        message: t("ach.checked", { reconciled: res.reconciled, review: res.review }),
        tone: "success",
      });
      await refresh();
    } catch (ex) {
      toast({ message: errorText(ex, t, "ach.saveFailed"), tone: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.wordsRow}>
      <Field label={t("ach.bankWords")} hint={t("ach.wordsFixHint")}>
        <Input value={value} maxLength={60} placeholder={schedule.company.toUpperCase()}
          onChange={(e) => setWords(e.target.value)} />
      </Field>
      <Button tone="secondary" perm="batches.update" busy={busy}
        disabled={value === schedule.bank_words}
        onClick={() => { void save(); }}>
        {t("ach.wordsSave")}
      </Button>
    </div>
  );
}

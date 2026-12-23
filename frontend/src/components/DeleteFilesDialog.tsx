import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteDevFiles, useDevDeletePreview, type DevDeletePreview,
} from "../api/developer";
import {
  InfoTip,
  Alert, Button, DateInput, ErrorState, Field, InfoList, InfoRow, Loading,
  Modal, ModalActions, useToast,
} from "./ui";
import { apiErrorMessage } from "../lib/api";
import { formatDate } from "../lib/datetime";
import { fmtNumber } from "../lib/formatters";
import { tn, useT } from "../i18n";
import styles from "./DeleteFilesDialog.module.css";

/**
 * Developer tab → Files → "Delete files" (owner, 2026-12-16): pick a
 * From / To range and delete every file of the store in it — register
 * events, day reports, failed files. A day not booked yet, and the
 * open day and every later one, cannot be picked (greyed out in the
 * calendars, refused when typed, and the server re-checks). Before
 * anything goes the server's count is shown, with the warning that
 * the files cannot be brought back, and one red "Delete N files".
 */
export function DeleteFilesDialog({
  open, onClose, locks,
}: {
  open: boolean;
  onClose: () => void;
  /** The preview without a range: the open day and the days not booked. */
  locks: DevDeletePreview;
}) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const unbooked = new Set(locks.unbooked_dates);
  const isLocked = (iso: string) => iso >= locks.open_day || unbooked.has(iso);
  const typed = (iso: string) => iso.length === 10;
  const lockedError = (iso: string) => (
    typed(iso) && isLocked(iso)
      ? t("dev.del.locked", { day: formatDate(iso) }) : undefined
  );
  const fromError = lockedError(from);
  const toError = lockedError(to)
    ?? (typed(from) && typed(to) && from > to ? t("dev.del.backwards") : undefined);
  const ready = typed(from) && typed(to) && !fromError && !toError;

  const preview = useDevDeletePreview(from, to, open && ready);
  const data = ready ? preview.data : undefined;
  const blocked = data?.blocked_dates ?? [];
  const total = data?.total ?? 0;
  const canDelete = !!data && blocked.length === 0 && total > 0;

  function close() {
    if (busy) return;
    setFrom("");
    setTo("");
    setError(null);
    onClose();
  }

  async function onDelete() {
    setBusy(true);
    setError(null);
    try {
      const result = await deleteDevFiles(from, to);
      toast({ message: tn("dev.del.done", result.deleted), tone: "success" });
      void qc.invalidateQueries({ queryKey: ["developer"] });
      setBusy(false);
      setFrom("");
      setTo("");
      onClose();
    } catch (err) {
      setError(apiErrorMessage(err, t("dev.del.error")));
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={close}
      disabled={busy}
      title={t("dev.del.title")}
      actions={(
        <ModalActions>
          <Button tone="secondary" size="lg" disabled={busy} onClick={close}>
            {t("common.cancel")}
          </Button>
          <Button
            tone="danger" size="lg" busy={busy} disabled={!canDelete || busy}
            onClick={() => { void onDelete(); }}
          >
            {tn("dev.del.confirm", total)}
          </Button>
        </ModalActions>
      )}
    >
      <p className={styles.intro}>
        {t("dev.del.intro")}
        <InfoTip text={t("dev.del.introTip")} />
      </p>
      <div className={styles.range}>
        <Field label={t("dev.del.from")} error={fromError}>
          <DateInput
            value={from}
            onChange={(e) => setFrom(e.target.value)}
            isDayDisabled={isLocked}
          />
        </Field>
        <Field label={t("dev.del.to")} error={toError}>
          <DateInput
            value={to}
            onChange={(e) => setTo(e.target.value)}
            isDayDisabled={isLocked}
          />
        </Field>
      </div>
      <p className={styles.hint}>
        {t("dev.del.lockedHint", { day: formatDate(locks.open_day) })}
      </p>

      {!ready && <p className={styles.hint}>{t("dev.del.pickRange")}</p>}
      {ready && preview.isLoading && <Loading />}
      {ready && preview.isError && (
        <ErrorState
          message={apiErrorMessage(preview.error, t("dev.del.previewFailed"))}
          onRetry={() => { void preview.refetch(); }}
          busy={preview.isFetching}
        />
      )}
      {data && blocked.length > 0 && (
        <Alert tone="error">
          {t("dev.del.blocked", { days: blocked.map((d) => formatDate(d)).join(", ") })}
        </Alert>
      )}
      {data && blocked.length === 0 && total === 0 && (
        <p className={styles.hint}>{t("dev.del.nothing")}</p>
      )}
      {data && blocked.length === 0 && total > 0 && (
        <>
          <InfoList>
            <InfoRow label={t("dev.del.journal")} value={fmtNumber(data.journal)} mono />
            <InfoRow label={t("dev.del.reports")} value={fmtNumber(data.reports)} mono />
            <InfoRow label={t("dev.del.failedKind")} value={fmtNumber(data.failed)} mono />
          </InfoList>
          <Alert tone="warning">{t("dev.del.warning")}</Alert>
        </>
      )}
      {error && <Alert tone="error">{error}</Alert>}
    </Modal>
  );
}

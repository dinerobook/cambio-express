import { useState, type FormEvent } from "react";

import {
  createReturnCheck, useRefreshReturnChecks, useReturnCheckDefaults,
  type ReturnCheckRow, type ReturnCheckWriteBody,
} from "../api/returnChecks";
import { apiErrorMessage } from "../lib/api";
import { Alert, Button, Modal, ModalActions, useToast } from "./ui";
import { ReturnCheckFields } from "./ReturnCheckFields";
import {
  canSaveReturnCheck, emptyReturnCheck, errorField, returnCheckBody,
  useBatchChoices,
} from "../lib/returnCheckDraft";
import { useT } from "../i18n";

// Add returned check is a popup on the Returned checks list and on a
// batch's page (owner, 2026-12-04: Add opens a popup, never a page;
// UI-STANDARDS "Popup or page"). Same fields, body and refusals as the
// check's own page (ReturnCheckFields). `batchId` presets the batch
// when it is opened from a batch.
//
// Mount it only while open: each open starts from a blank form.

export function ReturnCheckFormModal({ batchId = null, start, onClose, onCreated }: {
  batchId?: number | null;
  /** What is already known (Reconcile: the bank row's day and amount). */
  start?: Partial<ReturnCheckWriteBody>;
  onClose: () => void;
  /** Called instead of `onClose` once the check is saved. */
  onCreated?: (check: ReturnCheckRow) => void;
}) {
  const t = useT();
  const refresh = useRefreshReturnChecks();
  const toast = useToast();
  const [form, setForm] = useState<ReturnCheckWriteBody>(() => ({ ...emptyReturnCheck(batchId), ...start }));
  const { options, picked } = useBatchChoices(form.batch_id);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [field, setField] = useState<string | null>(null);

  // The store's default fee (Store settings → Money services) fills
  // the fee once it arrives, unless one was already typed.
  const defaults = useReturnCheckDefaults();
  const [seeded, setSeeded] = useState(false);
  if (!seeded && defaults.data) {
    setSeeded(true);
    const fee = defaults.data.return_check_fee;
    if (fee > 0 && !form.return_check_fee) setForm((f) => ({ ...f, return_check_fee: fee }));
  }

  function set<K extends keyof ReturnCheckWriteBody>(key: K, value: ReturnCheckWriteBody[K]) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null); setField(null);
    setBusy(true);
    try {
      const saved = await createReturnCheck(returnCheckBody(form, picked));
      void refresh();
      toast({ message: t("returnCheck.recorded"), tone: "success" });
      if (onCreated) onCreated(saved.return_check);
      else onClose();
    } catch (err) {
      setError(apiErrorMessage(err, t("returnCheck.saveFailed")));
      setField(errorField(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} title={t("returnCheck.newTitle")} size="lg"
      disabled={busy}
    >
      <form className="ds-form" onSubmit={(e) => { void onSubmit(e); }}>
        <ReturnCheckFields form={form} set={set} field={field} options={options} />
        {error && <Alert tone="error">{error}</Alert>}
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button
            type="submit" busy={busy}
            disabled={busy || !canSaveReturnCheck(form, picked)}
          >
            {busy ? t("transfer.saving") : t("returnCheck.create")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

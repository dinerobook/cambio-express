import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  createReturnCheck, useReturnCheckDefaults, type ReturnCheckWriteBody,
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

export function ReturnCheckFormModal({ batchId = null, onClose }: {
  batchId?: number | null;
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState<ReturnCheckWriteBody>(() => emptyReturnCheck(batchId));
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
      await createReturnCheck(returnCheckBody(form, picked));
      // The list and the batch's own list are cached.
      void qc.invalidateQueries({ queryKey: ["return-checks"] });
      toast({ message: t("returnCheck.recorded"), tone: "success" });
      onClose();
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

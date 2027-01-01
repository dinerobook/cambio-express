import { useState } from "react";

import {
  readDepartments, updateDepartment, type MissingDepartmentNumber,
} from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { Alert, Button, Modal, useToast } from "./ui";
import { t, useT } from "../i18n";

/** "Set up" on a number whose name fits a department that has none yet
 *  (a default one, made before the register sold on it; owner,
 *  2026-12-31): asked first, so a second one is not made beside it. */
export function NumberFitsModal({ number, onNo, onDone, onClose }: {
  /** The number that fits; null = closed. */
  number: MissingDepartmentNumber | null;
  /** It is another one: the form opens. */
  onNo: () => void;
  onDone: () => void;
  onClose: () => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fits = number?.fits;

  async function yes() {
    if (!number || !fits || busy) return;
    setBusy(true);
    setError(null);
    try {
      // The save says all its numbers: one somebody gave it since this
      // page was opened stays.
      const now = (await readDepartments()).departments.find((d) => d.id === fits.id);
      await updateDepartment(fits.id, {
        pos_codes: [...(now?.pos_codes ?? []), number.code],
      });
      toast({ message: t("dept.ask.saved", { name: fits.name }), tone: "success" });
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, t("dept.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={fits != null} size="sm" disabled={busy}
      onClose={() => { setError(null); onClose(); }}
      title={t("dept.fits.title", { code: number?.code ?? "" })}
      actions={(
        <>
          <Button
            tone="secondary" type="button" disabled={busy}
            onClick={() => { setError(null); onNo(); }}
          >
            {t("dept.fits.no")}
          </Button>
          <Button type="button" busy={busy} disabled={busy} onClick={() => { void yes(); }}>
            {t("dept.fits.yes")}
          </Button>
        </>
      )}
    >
      {error && <Alert tone="error">{error}</Alert>}
      {number?.name && <p>{t("dept.fits.register", { name: number.name })}</p>}
      <p><strong>{t("dept.fits.ask", { name: fits?.name ?? "" })}</strong></p>
    </Modal>
  );
}

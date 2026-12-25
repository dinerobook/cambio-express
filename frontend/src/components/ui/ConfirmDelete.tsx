import { useState, type ReactNode } from "react";

import { t, useT } from "../../i18n";
import { apiErrorMessage } from "../../lib/api";
import { ConfirmDialog } from "./Modal";
import { useToast } from "./Toast";

/** Ask before a row is deleted, delete it, and say how it went: the
 *  one Delete dialog every list uses. `item` is the row waiting for a
 *  yes (null = closed). A refusal shows inside the dialog, where the
 *  person is looking. The row's Delete itself is a `RowActions` item
 *  with `tone: "danger"` and the Delete box as its `perm`. */
export function ConfirmDelete<T>({
  item, title, message, run, done, failed, onDone, onClose,
}: {
  item: T | null;
  title: (item: T) => string;
  message: (item: T) => ReactNode;
  run: (item: T) => Promise<unknown>;
  /** The toast once it is gone. */
  done: (item: T) => string;
  /** Said when the server gave no reason of its own. */
  failed: string;
  /** After the dialog closed on a delete that worked. */
  onDone?: () => void;
  onClose: () => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function close() {
    setError(null);
    onClose();
  }

  async function confirm(row: T) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await run(row);
      toast({ message: done(row), tone: "success" });
      close();
      onDone?.();
    } catch (err) {
      setError(apiErrorMessage(err, failed));
    } finally {
      setBusy(false);
    }
  }

  return (
    <ConfirmDialog
      open={item != null}
      title={item != null ? title(item) : ""}
      message={item != null ? message(item) : ""}
      confirmLabel={t("common.delete")}
      confirmTone="danger"
      busy={busy}
      error={error}
      onConfirm={() => { if (item != null) void confirm(item); }}
      onCancel={close}
    />
  );
}

import { useState, type FormEvent } from "react";

import { lookupScanCode, type ScanLookup } from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { Alert, Button, Field, Input, Modal, ModalActions } from "./ui";
import { t, useT } from "../i18n";

// "+ New item" on a purchase invoice: an item the price book does not
// have, put on the paper by hand. Its name and its number are asked
// here; department, price, case and cost are boxes of its line, as for a
// scanned one. A number that is somebody already is that item: the
// person is told whose it is, and nothing is made twice.

export interface NewItemDraft { name: string; code: string }

export function InvoiceNewItem({ draft, onChange, nameOf, onAdd, onClose }: {
  /** null = closed. The page holds it: a scan goes in its number. */
  draft: NewItemDraft | null;
  onChange: (next: NewItemDraft) => void;
  /** The name of a new item on this invoice already. */
  nameOf: (code: string) => string;
  /** `name`: what the new item is called; "" = one that has a name. */
  onAdd: (found: ScanLookup, name: string) => void;
  onClose: () => void;
}) {
  useT(); // re-render on a language switch
  const [busy, setBusy] = useState(false);
  return (
    <Modal
      open={draft != null} disabled={busy} onClose={onClose}
      title={t("invForm.newItem")}
    >
      {draft != null && (
        <NewItemForm
          draft={draft} onChange={onChange} nameOf={nameOf} onAdd={onAdd}
          onClose={onClose} busy={busy} setBusy={setBusy}
        />
      )}
    </Modal>
  );
}

function NewItemForm({ draft, onChange, nameOf, onAdd, onClose, busy, setBusy }: {
  draft: NewItemDraft;
  onChange: (next: NewItemDraft) => void;
  nameOf: (code: string) => string;
  onAdd: (found: ScanLookup, name: string) => void;
  onClose: () => void;
  busy: boolean;
  setBusy: (busy: boolean) => void;
}) {
  const [asked, setAsked] = useState(false);
  // What came of the number it was asked with; another one starts over.
  const [wrong, setWrong] = useState({ code: "", text: "" });
  const [had, setHad] = useState<{ code: string; name: string; found: ScanLookup } | null>(null);
  const name = draft.name.trim();
  const code = draft.code.trim();
  const known = had?.code === code ? had : null;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    e.stopPropagation(); // never the invoice form behind the popup
    setAsked(true);
    if (busy || known || !name || !code) return;
    setBusy(true);
    try {
      const found = await lookupScanCode(code);
      const whose = found.item?.name ?? nameOf(found.code);
      if (found.kind === "invalid") setWrong({ code, text: t("item.scanBad") });
      else if (whose) setHad({ code, name: whose, found });
      else onAdd(found, name);
    } catch (err) {
      setWrong({ code, text: apiErrorMessage(err, t("item.findFailed")) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form" noValidate>
      <Field
        label={t("pb.itemName")}
        error={asked && !name ? t("invForm.nameNeeded") : undefined}
      >
        <Input
          type="text" value={draft.name} maxLength={160} autoComplete="off"
          onChange={(e) => onChange({ ...draft, name: e.target.value })}
        />
      </Field>
      <Field
        label={t("invForm.newCode")} hint={t("invForm.newCodeHint")}
        error={asked && !code ? t("invForm.newCodeNeeded")
          : wrong.code === code && wrong.text ? wrong.text : undefined}
      >
        <Input
          type="text" value={draft.code} maxLength={80}
          autoComplete="off" autoCorrect="off" spellCheck={false}
          onChange={(e) => onChange({ ...draft, code: e.target.value })}
        />
      </Field>
      {known && (
        <Alert tone="warning">
          {t("invForm.newTaken", { name: known.name })}
          <div className="ds-alert-actions">
            <Button size="sm" type="button" onClick={() => onAdd(known.found, "")}>
              {t("invForm.newAddKnown", { name: known.name })}
            </Button>
          </div>
        </Alert>
      )}
      <ModalActions>
        <Button tone="secondary" type="button" disabled={busy} onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy || known != null}>
          {t("invForm.newAdd")}
        </Button>
      </ModalActions>
    </form>
  );
}

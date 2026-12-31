import { useState, type FormEvent, type ReactNode } from "react";

import { lookupScanCode, type ScanLookup } from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  lineProblem, newItemGap, type LineDraft, type NewItemDraft,
  type NewItemGap, type NewItemPart,
} from "../lib/invoiceLines";
import { DepartmentPicker } from "./DepartmentPicker";
import { MarginInput } from "./MarginInput";
import {
  Alert, Button, ErrorState, Field, Input, Modal, ModalActions, MoneyInput,
} from "./ui";
import styles from "./InvoiceNewItem.module.css";
import { t, tn, useT } from "../i18n";

// The two popups of an item the price book does not have yet, on a
// purchase invoice. InvoiceNewItem puts one on the paper by hand, by its
// name and its number; InvoiceFinishItem says what a scanned number is.
// Both ask the same: its name, its department and what it sells at. It
// is in the price book after Verify, not before.

/** The one button of a new item's line. `open`: nobody said enough about
 *  it yet. */
export function FinishButton({ line, open, onFinish }: {
  line: LineDraft;
  open: boolean;
  onFinish: (code: string) => void;
}) {
  const name = line.name || line.code;
  return (
    <Button
      size="sm" tone={open ? "primary" : "secondary"} data-finish=""
      aria-label={t(open ? "invForm.addAsNewOf" : "invForm.changeNewOf", { name })}
      onClick={() => onFinish(line.code)}
    >
      {t(open ? "invForm.addAsNew" : "invForm.changeNew")}
    </Button>
  );
}

/** What the store calls it, where it belongs and what it sells at.
 *  `children` come after the name. */
function Boxes({
  item, cost = 0, onChange, gap, whole = false, startsLower = false, children,
}: {
  item: NewItemPart;
  /** What one costs on this invoice; 0 = not typed yet. */
  cost?: number;
  onChange: (change: Partial<NewItemPart>) => void;
  /** The one that is asked for now. */
  gap: NewItemGap | "wrongPrice" | null;
  /** Its department and price cannot wait. */
  whole?: boolean;
  /** The cursor starts in a box of `children`, not on the name. */
  startsLower?: boolean;
  children?: ReactNode;
}) {
  const loaded = useDepartments();
  const departments = loaded.data?.departments ?? [];
  const canPick = departments.length > 0 || canDo("departments.create");
  return (
    <>
      <Field
        label={t("pb.itemName")} required
        error={gap === "name" ? t("invForm.nameNeeded") : undefined}
      >
        <Input
          type="text" value={item.name} maxLength={160} autoComplete="off"
          autoFocus={!startsLower} // also of the next one, in the same popup
          onChange={(e) => onChange({ name: e.target.value })}
        />
      </Field>
      {children}
      {loaded.isError && (
        <ErrorState
          message={t("invForm.departmentsFailed")}
          onRetry={() => { void loaded.refetch(); }}
        />
      )}
      {loaded.data != null && !canPick && (
        <p className={`ds-muted ${styles.note}`}>{t("item.departmentsByOthers")}</p>
      )}
      {canPick && (
        <DepartmentPicker
          label={t("dept.colDepartment")} value={item.departmentId} required={whole}
          onPick={(departmentId) => onChange({ departmentId })}
          error={gap === "department" ? t("invForm.departmentNeeded") : undefined}
        />
      )}
      <div className={styles.price}>
        <MoneyInput
          label={t("item.retailPrice")} value={item.price} fullWidth required={whole}
          onChange={(price) => onChange({ price })}
          error={gap === "wrongPrice" ? t("invForm.tooMuch")
            : gap === "price" ? t("invForm.priceNeeded") : undefined}
        />
        {cost > 0 && (
          <MarginInput
            price={item.price} cost={cost} onPrice={(price) => onChange({ price })}
            hint={t("invForm.oneCosts", { amount: fmtMoney2(cost) })}
          />
        )}
      </div>
    </>
  );
}

/** On to the first box that is still wrong, once it says so. */
function toWrongBox(form: HTMLFormElement) {
  window.setTimeout(() => (
    form.querySelector<HTMLElement>("[aria-invalid='true']")?.focus()));
}

// ── A number that was scanned ──

export function InvoiceFinishItem({
  line, one, left, onChange, onNext, onStoreUse, onClose, focusAfter,
}: {
  /** null = closed. What is typed goes on the line at once. */
  line: LineDraft | null;
  /** What one of it costs (`costsOfOne`). */
  one: number | null;
  /** How many more wait to be finished. */
  left: number;
  onChange: (change: Partial<NewItemPart>) => void;
  onNext: () => void;
  onStoreUse: () => void;
  onClose: () => void;
  focusAfter: () => HTMLElement | null;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={line != null} onClose={onClose} focusAfter={focusAfter}
      title={t("invForm.addAsNew")}
    >
      {line != null && (
        <FinishForm
          key={line.code} line={line} one={one} left={left} onChange={onChange}
          onNext={onNext} onStoreUse={onStoreUse} onClose={onClose}
        />
      )}
    </Modal>
  );
}

function FinishForm({ line, one, left, onChange, onNext, onStoreUse, onClose }: {
  line: LineDraft;
  one: number | null;
  left: number;
  onChange: (change: Partial<NewItemPart>) => void;
  onNext: () => void;
  onStoreUse: () => void;
  onClose: () => void;
}) {
  const departments = useDepartments().data?.departments ?? [];
  const [asked, setAsked] = useState(false);
  const wrongPrice = lineProblem(line) === "price";
  const gap = wrongPrice ? "wrongPrice" : newItemGap(line, departments);

  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setAsked(true);
    if (gap != null) return toWrongBox(e.currentTarget);
    (left > 0 ? onNext : onClose)();
  }

  return (
    // A scan leaves what was typed here as it was, like on its line.
    <form onSubmit={onSubmit} className="ds-form" noValidate data-line={line.key}>
      <p className={styles.which}>
        <strong>{line.code}</strong>
        {left > 0 && <span>{tn("invForm.moreAfter", left, fmtNumber)}</span>}
      </p>
      <Boxes
        item={line} cost={one ?? 0} onChange={onChange} whole
        gap={asked || wrongPrice ? gap : null}
      />
      <p className={`ds-muted ${styles.note}`}>{t("invForm.storeUseHint")}</p>
      <ModalActions>
        <Button tone="ghost" type="button" onClick={onStoreUse}>
          {t("invForm.storeUse")}
        </Button>
        <Button tone="secondary" type="button" onClick={onClose}>
          {t("invForm.finishLater")}
        </Button>
        <Button type="submit">
          {t(left > 0 ? "invForm.nextNew" : "invForm.done")}
        </Button>
      </ModalActions>
    </form>
  );
}

// ── One by hand ──

export function InvoiceNewItem({
  draft, onChange, nameOf, onAdd, onClose, busy, onBusy, focusAfter,
}: {
  /** null = closed. The page holds it: a scan goes in its number, also
   *  while a department of it is being saved. */
  draft: NewItemDraft | null;
  onChange: (change: Partial<NewItemDraft>) => void;
  /** The name of a new item on this invoice already. */
  nameOf: (code: string) => string;
  /** `typed`: what it is; null = its number is one that has a name. */
  onAdd: (found: ScanLookup, typed: NewItemPart | null) => void;
  onClose: () => void;
  /** Its number is being looked up. */
  busy: boolean;
  onBusy: (busy: boolean) => void;
  /** Where the cursor goes when it closes. */
  focusAfter: () => HTMLElement | null;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={draft != null} disabled={busy} onClose={onClose} focusAfter={focusAfter}
      title={t("itemList.newItemTitle")}
    >
      {draft != null && (
        <NewItemForm
          draft={draft} onChange={onChange} nameOf={nameOf} onAdd={onAdd}
          onClose={onClose} busy={busy} onBusy={onBusy}
        />
      )}
    </Modal>
  );
}

function NewItemForm({ draft, onChange, nameOf, onAdd, onClose, busy, onBusy }: {
  draft: NewItemDraft;
  onChange: (change: Partial<NewItemDraft>) => void;
  nameOf: (code: string) => string;
  onAdd: (found: ScanLookup, typed: NewItemPart | null) => void;
  onClose: () => void;
  busy: boolean;
  onBusy: (busy: boolean) => void;
}) {
  const [asked, setAsked] = useState(false);
  // What came of the number it was asked with; another one starts over.
  const [wrong, setWrong] = useState({ code: "", text: "" });
  const [had, setHad] = useState<{ code: string; name: string; found: ScanLookup } | null>(null);
  const name = draft.name.trim();
  const code = draft.code.trim();
  const known = had?.code === code ? had : null;
  // Its name came from the search: what is asked is its number.
  const [named] = useState(name !== "" && code === "");

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setAsked(true);
    if (busy || known) return;
    // Its department and price may wait; a name and a number make it one.
    if (!name || !code) return toWrongBox(e.currentTarget);
    onBusy(true);
    try {
      const found = await lookupScanCode(code);
      const whose = found.item?.name ?? nameOf(found.code);
      if (found.kind === "invalid") setWrong({ code, text: t("item.scanBad") });
      else if (whose) setHad({ code, name: whose, found });
      else onAdd(found, { name, departmentId: draft.departmentId, price: draft.price });
    } catch (err) {
      setWrong({ code, text: apiErrorMessage(err, t("item.findFailed")) });
    } finally {
      onBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form" noValidate>
      <Boxes
        item={draft} onChange={onChange} startsLower={named}
        gap={asked && !name ? "name" : null}
      >
        <Field
          label={t("item.upc")} hint={t("invForm.newCodeHint")} required
          error={asked && !code ? t("invForm.newCodeNeeded")
            : wrong.code === code && wrong.text ? wrong.text : undefined}
        >
          <Input
            type="text" value={draft.code} maxLength={80}
            autoFocus={named}
            autoComplete="off" autoCorrect="off" spellCheck={false}
            onChange={(e) => onChange({ code: e.target.value })}
          />
        </Field>
      </Boxes>
      {known && (
        <Alert tone="warning">
          {t("item.codeTaken", { name: known.name })}
          <div className="ds-alert-actions">
            <Button
              size="sm" type="button" style={{ whiteSpace: "normal" }}
              onClick={() => onAdd(known.found, null)}
            >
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
          {t("itemList.newItemTitle")}
        </Button>
      </ModalActions>
    </form>
  );
}

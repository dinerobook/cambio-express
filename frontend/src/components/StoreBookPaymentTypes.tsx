import {
  useState, type Dispatch, type FormEvent, type SetStateAction,
} from "react";

import {
  deleteStoreBookPaymentType, saveStoreBookAccounts, type StoreBookAccounts, type StoreBookPaymentType,
  type StoreBookPaymentPlace,
} from "../api/storebook";
import { apiErrorMessage } from "../lib/api";
import { formatDayLabel } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { PAYMENT_PLACES, placeOption } from "../lib/paymentPlaces";
import { lineNaming } from "../lib/storeBookLines";
import type { UnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, Card, ConfirmDialog, DataTable, EmptyState, FormActions,
  Input, Pill, RowActions, Section, Select, useToast, type DataColumn,
} from "./ui";
import { useT } from "../i18n";
import AddPaymentType from "./AddPaymentType";
import styles from "./StoreBookPaymentTypes.module.css";

// The Chart of accounts page's Payment types tab (owner, 2026-12-14).
//
// Passport's day close names a way of paying by a NUMBER only
// (`sales / MOP / <n>`), and the number is each store's own Passport
// setup (Tender maintenance): 3 can be a card in one store and a check
// in the next. So the store says what each number is. Cards on the
// daily book adds up the numbers placed as cards; pay at the pump is
// already in the register's own pay-at-pump total; cash and "not on the
// sheet" go on no line. A number nobody set is not placed (no
// starting guess, owner 2026-12-15) and the bell asks for it. The
// rules live on the server (`api/Modules/StoreBook/Services/payment_types.py`).
//
// "Add payment type" (owner, 2026-12-24) is for a store the register
// has sent nothing for yet, or a way of paying it has not used yet: a
// day close names only the ones used that day. A number typed by
// mistake can be deleted while the register has not sent it.
//
// The draft (what was changed and not saved) and its unsaved guard
// belong to the page, like the Departments tab's: switching to another
// tab and back keeps what was typed, and leaving the page from any tab
// asks first.

/** One payment type number as the person left it on the tab. */
export type PaymentTypeDraft = { place: StoreBookPaymentPlace | null; name: string };
/** Only what the person changed and has not saved, by number. */
export type PaymentTypeDrafts = Record<string, PaymentTypeDraft>;
type Draft = PaymentTypeDraft;

export default function StoreBookPaymentTypes({
  data, onChange, draft, setDraft, guard,
}: {
  data: StoreBookAccounts;
  onChange: (next: StoreBookAccounts) => void;
  /** Kept by the page, so a tab switch never drops it. */
  draft: PaymentTypeDrafts;
  setDraft: Dispatch<SetStateAction<PaymentTypeDrafts>>;
  /** The page's guard over `draft`. */
  guard: UnsavedGuard;
}) {
  const t = useT();
  const toast = useToast();
  const rows = data.payment_types;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<StoreBookPaymentType | null>(null);
  const lineNames = lineNaming(data);

  const saved = (r: StoreBookPaymentType): Draft => ({ place: r.place, name: r.name });
  const current = (r: StoreBookPaymentType): Draft => draft[r.code] ?? saved(r);
  const changed = rows.filter((r) => {
    const c = current(r);
    return c.place !== r.place || c.name.trim() !== r.name;
  });
  const dirty = changed.length > 0;

  function edit(r: StoreBookPaymentType, next: Partial<Draft>) {
    setError(null);
    setDraft((prev) => ({ ...prev, [r.code]: { ...current(r), ...next } }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!dirty || busy) return;
    // A number still not placed cannot be saved without a place.
    const missing = changed.find((r) => current(r).place == null);
    if (missing) {
      setError(t("pay.needPlace", { code: missing.code }));
      return;
    }
    const nameless = changed.find((r) => current(r).place === "own" && !current(r).name.trim());
    if (nameless) {
      setError(t("pay.needName", { code: nameless.code }));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const next = await saveStoreBookAccounts({
        payment_types: changed.map((r) => ({
          code: r.code,
          place: current(r).place as StoreBookPaymentPlace,
          name: current(r).name.trim(),
          add: false,
        })),
      });
      onChange(next);
      setDraft({});
      toast({ message: t("pay.saved"), tone: "success" });
    } catch (err) {
      setError(apiErrorMessage(err, t("pay.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function onDelete() {
    if (!deleting || busy) return;
    const code = deleting.code;
    setBusy(true);
    setError(null);
    try {
      onChange(await deleteStoreBookPaymentType(code));
      setDraft((prev) => Object.fromEntries(
        Object.entries(prev).filter(([c]) => c !== code),
      ));
      toast({ message: t("pay.deleted", { code }), tone: "success" });
    } catch (err) {
      setError(apiErrorMessage(err, t("pay.deleteFailed")));
    } finally {
      setDeleting(null);
      setBusy(false);
    }
  }

  /** Under the picker: the line an own one is on, or a warning. */
  function note(r: StoreBookPaymentType): string | null {
    const c = current(r);
    if (c.place === "none") return t("pay.note.none");
    if (c.place !== "own") return null;
    return r.place === "own" && r.line
      ? t("pay.onLine", { name: lineNames.get(r.line) ?? r.name })
      : t("pay.note.own");
  }

  const columns: DataColumn<StoreBookPaymentType>[] = [
    {
      key: "code", header: t("pay.col.number"), label: t("pay.col.number"),
      render: (r) => <span className={styles.code}>{r.code}</span>,
    },
    {
      key: "name", header: t("pay.col.name"), label: t("pay.col.name"),
      render: (r) => (
        <Input
          className={styles.name}
          value={current(r).name} maxLength={40} disabled={busy}
          placeholder={t("pay.namePlaceholder")}
          aria-label={t("pay.nameAria", { code: r.code })}
          onChange={(e) => edit(r, { name: e.target.value })}
        />
      ),
    },
    {
      key: "place", header: t("pay.col.goesTo"), label: t("pay.col.goesTo"),
      render: (r) => {
        const place = current(r).place;
        const under = note(r);
        return (
          <div className={styles.place}>
            <Select
              value={place ?? ""} disabled={busy}
              aria-label={t("pay.placeAria", { code: r.code })}
              onChange={(e) => edit(r, { place: e.target.value as StoreBookPaymentPlace })}
            >
              {place == null && <option value="" disabled>{t("pay.place.choose")}</option>}
              {PAYMENT_PLACES.map((p) => (
                <option key={p} value={p}>{t(placeOption(p))}</option>
              ))}
            </Select>
            {place == null && <Pill tone="warning" dot>{t("pay.notPlaced")}</Pill>}
            {under && <span className={styles.note}>{under}</span>}
          </div>
        );
      },
    },
    {
      key: "last", header: t("pay.col.lastClose"), label: t("pay.col.lastClose"),
      align: "right",
      render: (r) => (
        r.last_amount_cents == null || !r.last_date
          ? <span className="ds-muted">—</span>
          : (
            <span className={styles.last}>
              <span className="ds-mono">{fmtMoney2(r.last_amount_cents / 100)}</span>
              <span className={styles.hint}>{formatDayLabel(r.last_date)}</span>
            </span>
          )
      ),
    },
    // Only a number the register never sent can go.
    ...(rows.some((r) => r.last_date == null) ? [{
      key: "actions", header: "", label: "", align: "right" as const,
      render: (r: StoreBookPaymentType) => (r.last_date == null ? (
        <RowActions
          title={r.name || r.code}
          actions={[{
            label: t("common.delete"), tone: "danger" as const,
            perm: "chart_of_accounts.update", disabled: busy,
            onClick: () => setDeleting(r),
          }]}
        />
      ) : null),
    }] : []),
  ];

  const addButton = (
    <Button type="button" perm="chart_of_accounts.update" onClick={() => setAdding(true)}>
      {t("pay.add")}
    </Button>
  );

  return (
    <>
    <form onSubmit={onSubmit} className={styles.form}>
      <Section
        title={t("coa.tab.payments")} tip={t("pay.intro")}
        actions={rows.length > 0 ? addButton : undefined}
      >
        {rows.length === 0 ? (
          <Card>
            <EmptyState
              title={t("pay.empty.title")} body={t("pay.empty.body")} cta={addButton}
            />
          </Card>
        ) : (
          <DataTable
            columns={columns} rows={rows} rowKey={(r) => r.code}
            emptyTitle={t("pay.empty.title")}
          />
        )}
      </Section>
      {error && <Alert tone="error">{error}</Alert>}
      {rows.length > 0 && (
        <FormActions guard={guard} note={t("coa.applies")}>
          <Button
            tone="secondary" disabled={!dirty || busy}
            onClick={() => { setDraft({}); setError(null); }}
          >
            {t("permEditor.discard")}
          </Button>
          <Button type="submit" busy={busy} disabled={!dirty || busy}>
            {t("common.saveChanges")}
          </Button>
        </FormActions>
      )}
    </form>
    {adding && (
      <AddPaymentType
        taken={rows.map((r) => r.code)}
        onAdded={onChange} onClose={() => setAdding(false)}
      />
    )}
    <ConfirmDialog
      open={deleting != null}
      title={t("pay.deleteTitle", { code: deleting?.code ?? "" })}
      message={t("pay.deleteBody")}
      confirmLabel={t("common.delete")} confirmTone="danger" busy={busy}
      onConfirm={() => { void onDelete(); }}
      onCancel={() => setDeleting(null)}
    />
    </>
  );
}

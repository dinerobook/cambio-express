import {
  useState, type Dispatch, type FormEvent, type SetStateAction,
} from "react";

import {
  saveStoreBookAccounts, type StoreBookAccounts, type StoreBookPaymentType,
  type StoreBookPaymentPlace,
} from "../api/storebook";
import { apiErrorMessage } from "../lib/api";
import { formatDayLabel } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import type { UnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, Card, DataTable, EmptyState, FormActions, Input, Pill,
  Section, Select, useToast, type DataColumn,
} from "./ui";
import { useT, type MessageKey } from "../i18n";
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
// The draft (what was changed and not saved) and its unsaved guard
// belong to the page, like the Departments tab's: switching to another
// tab and back keeps what was typed, and leaving the page from any tab
// asks first.

const PLACES: { key: StoreBookPaymentPlace; label: MessageKey }[] = [
  { key: "cash", label: "pay.place.cash" },
  { key: "card", label: "pay.place.card" },
  { key: "pump", label: "pay.place.pump" },
  { key: "none", label: "pay.place.none" },
  // Lines of their own, switched on by the first number put there
  // (owner, 2026-12-16): EBT (P9) and the store's own loyalty reward
  // paid as a tender, e.g. Cartzie (P7).
  { key: "ebt", label: "pay.place.ebt" },
  { key: "loyalty", label: "pay.place.loyalty" },
];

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
    setBusy(true);
    setError(null);
    try {
      const next = await saveStoreBookAccounts({
        payment_types: changed.map((r) => ({
          code: r.code,
          place: current(r).place as StoreBookPaymentPlace,
          name: current(r).name.trim(),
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
        return (
          <div className={styles.place}>
            <Select
              value={place ?? ""} disabled={busy}
              aria-label={t("pay.placeAria", { code: r.code })}
              onChange={(e) => edit(r, { place: e.target.value as StoreBookPaymentPlace })}
            >
              {place == null && <option value="" disabled>{t("pay.place.choose")}</option>}
              {PLACES.map((p) => <option key={p.key} value={p.key}>{t(p.label)}</option>)}
            </Select>
            {place == null && <Pill tone="warning" dot>{t("pay.notPlaced")}</Pill>}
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
  ];

  return (
    <form onSubmit={onSubmit} className={styles.form}>
      <Section title={t("coa.tab.payments")}>
        <p className={styles.intro}>{t("pay.intro")}</p>
        {rows.length === 0 ? (
          <Card>
            <EmptyState title={t("pay.empty.title")} body={t("pay.empty.body")} />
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
  );
}

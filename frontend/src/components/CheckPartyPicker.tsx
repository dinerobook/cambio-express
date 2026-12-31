// Find a check cashing customer or company as you type and pick it:
// the search box and its results, used by the two columns of Cash a
// check and by the popup that corrects a check.

import { useState, type ReactNode } from "react";

import { useCheckCompanies, useCheckCustomers } from "../api/checkCashing";
import { PartyStatusPill } from "./CheckCashingFields";
import { Field, Input } from "./ui";
import { useT } from "../i18n";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import styles from "../routes/CheckCashing.module.css";

export function PickRow({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className={styles.pickRow} onClick={onClick}>
      {children}
    </button>
  );
}

export function CheckPartyPicker({ kind, onPick, onSearch, autoFocus }: {
  kind: "customers" | "companies";
  onPick: (id: number, name: string) => void;
  /** What is typed, for a "New customer" that starts from it. */
  onSearch?: (q: string) => void;
  autoFocus?: boolean;
}) {
  const t = useT();
  const [q, setQ] = useState("");
  const settled = useDebouncedValue(q.trim());
  const on = settled.length >= 2;
  const customers = useCheckCustomers({ q: settled, perPage: 8 }, on && kind === "customers");
  const companies = useCheckCompanies({ q: settled, perPage: 8 }, on && kind === "companies");
  const rows = kind === "customers"
    ? customers.data?.rows.map((r) => ({
      id: r.id, name: r.full_name, status: r.status, id_summary: r.id_summary,
    }))
    : companies.data?.rows.map((r) => ({
      id: r.id, name: r.name, status: r.status, id_summary: "",
    }));

  return (
    <>
      <Field label={t(kind === "customers" ? "checkCashing.findCustomer" : "checkCashing.findCompany")}>
        <Input
          type="search" maxLength={kind === "customers" ? 120 : 160} value={q}
          autoFocus={autoFocus}
          onChange={(e) => { setQ(e.target.value); onSearch?.(e.target.value.trim()); }}
        />
      </Field>
      <div className={styles.pickList}>
        {on && rows?.map((r) => (
          <PickRow key={r.id} onClick={() => onPick(r.id, r.name)}>
            <span className={styles.name}>{r.name}</span>
            <span className={styles.statusCell}>
              {r.id_summary && <span className={styles.mono}>{r.id_summary}</span>}
              <PartyStatusPill status={r.status} />
            </span>
          </PickRow>
        ))}
        {on && rows?.length === 0 && (
          <p className={styles.note}>{t("checkCashing.noMatch")}</p>
        )}
      </div>
    </>
  );
}

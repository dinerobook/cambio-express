import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { saveProfitOwners, type ProfitOwnerShare } from "../api/monthly";
import {
  Alert, Button, Card, Field, Input, Modal, ModalActions, MoneyInput, Section, useToast,
} from "./ui";
import { StatementTable } from "./StatementTable";
import { apiErrorMessage } from "../lib/api";
import { hasPermission } from "../lib/permissions";
import { splitAmount, toBp } from "../lib/profitSplit";
import { useT } from "../i18n";
import styles from "./ProfitSplit.module.css";

// Who shares the month's profit (Monthly INVARIANTS "Profit split"):
// each owner's part of the net profit, or of any amount typed over it.
// The amount is a calculator, never saved.

export function ProfitSplit({ owners, netProfit, closed }: {
  owners: ProfitOwnerShare[];
  netProfit: number;
  /** A closed month keeps the shares it was closed with. */
  closed: boolean;
}) {
  const t = useT();
  const [editing, setEditing] = useState(false);
  const [typed, setTyped] = useState<number | null>(null);
  const canEdit = hasPermission("profit_split", "update") && !closed;
  if (owners.length === 0 && !canEdit) return null;
  const amount = typed ?? netProfit;
  const parts = splitAmount(amount, owners.map((o) => o.percent));
  return (
    <Section
      title={t("split.title")}
      tip={t("split.tip")}
      actions={canEdit && (
        <Button size="sm" tone="secondary" onClick={() => setEditing(true)}>
          {t(owners.length > 0 ? "split.edit" : "split.setUp")}
        </Button>
      )}
    >
      {owners.length > 0 && (
        <Card>
          <div className={styles.amount}>
            <MoneyInput
              label={t("split.amount")} value={amount} onChange={setTyped} allowNegative
            />
            {typed !== null && typed !== netProfit && (
              <Button size="sm" tone="ghost" onClick={() => setTyped(null)}>
                {t("split.useNet")}
              </Button>
            )}
          </div>
          <StatementTable
            empty=""
            rows={owners.map((o, i) => ({
              key: o.name, name: o.name, note: `${o.percent}%`, amount: parts[i],
            }))}
            total={amount}
            totalLabel={t("split.total")}
          />
        </Card>
      )}
      {editing && <OwnersModal owners={owners} onClose={() => setEditing(false)} />}
    </Section>
  );
}

interface Row { id: number; name: string; percent: number }

function OwnersModal({ owners, onClose }: {
  owners: ProfitOwnerShare[]; onClose: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const client = useQueryClient();
  const [rows, setRows] = useState<Row[]>(() => (
    owners.length > 0 ? owners.map((o, id) => ({ ...o, id })) : [{ id: 0, name: "", percent: 100 }]
  ));
  const [nextId, setNextId] = useState(owners.length + 1);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const sum = rows.reduce((n, r) => n + toBp(r.percent), 0);
  const adds = rows.length === 0 || sum === 10_000;
  const change = (id: number, next: Partial<Row>) => (
    setRows(rows.map((r) => (r.id === id ? { ...r, ...next } : r))));

  function add() {
    setRows([...rows, { id: nextId, name: "", percent: Math.max(0, 10_000 - sum) / 100 }]);
    setNextId(nextId + 1);
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await saveProfitOwners(rows.map(({ name, percent }) => ({ name, percent })));
      void client.invalidateQueries({ queryKey: ["monthly"] });
      toast({ message: t("split.saved"), tone: "success" });
      onClose();
    } catch (e2) {
      setErr(apiErrorMessage(e2, t("split.saveFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={t("split.edit")} disabled={busy}>
      <form onSubmit={(e) => { void save(e); }} className={styles.form}>
        {err && <Alert tone="error">{err}</Alert>}
        {rows.map((r, i) => (
          <div key={r.id} className={styles.owner}>
            <Field label={t("split.owner", { n: i + 1 })}>
              <Input
                value={r.name} maxLength={60} required
                onChange={(e) => change(r.id, { name: e.target.value })}
              />
            </Field>
            <MoneyInput
              label={t("split.percent")} prefix="" fullWidth value={r.percent} required
              onChange={(percent) => change(r.id, { percent })}
            />
            <Button
              size="sm" tone="ghost" aria-label={t("split.removeOwner", { n: i + 1 })}
              onClick={() => setRows(rows.filter((x) => x.id !== r.id))}
            >
              {t("split.remove")}
            </Button>
          </div>
        ))}
        <div className={styles.foot}>
          <Button size="sm" tone="secondary" onClick={add} disabled={rows.length >= 20}>
            {t("split.add")}
          </Button>
          {!adds && <span role="status">{t("split.sum", { pct: sum / 100 })}</span>}
        </div>
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy} disabled={busy || !adds}>{t("common.save")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

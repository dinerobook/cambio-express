import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import type { components } from "../api/openapi";
import {
  InfoTip,
  Alert, Button, Checkbox, ConfirmDialog, Empty, ErrorState, Field, Input, Modal,
  ModalActions, PageHeader, PageShell, PageSkeleton, Pill, RowActions, Section,
  Table, Textarea, tdStyle, thStyle, useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, tn, useT } from "../i18n";
import styles from "./SuperadminBanks.module.css";

// /superadmin/banks — the banks a store's money services can run
// through, with their own rules (owner, 2026-12-18, Q28: "Once I have
// it I can set it up on the superadmin of the software side and it can
// be used by the users just like Nizari has pre-built rules"). A store
// picks one in Settings → Money services; editing a bank changes no
// row already answered (BankSync INVARIANTS "The bank and its rules").

type Bank = components["schemas"]["BankCatalogRow"];
type List = components["schemas"]["BankCatalogListResponse"];
type RuleDraft = { words: string; msb_only: boolean };

const URL = "/api/v2/superadmin/banks";
const KEY = ["superadmin", "banks"] as const;

export default function SuperadminBanks() {
  useT();
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery<List>({
    queryKey: KEY,
    queryFn: () => api<List>(URL),
    enabled: canDo("sa_banks.read"),
  });
  const [editing, setEditing] = useState<Bank | "new" | null>(null);
  const [removing, setRemoving] = useState<Bank | null>(null);
  const [busy, setBusy] = useState(false);
  const [removeErr, setRemoveErr] = useState<string | null>(null);

  if (list.isLoading) return <PageSkeleton />;
  const rows = list.data?.rows ?? [];

  async function onRemove(bank: Bank) {
    setBusy(true);
    setRemoveErr(null);
    try {
      await api(`${URL}/${bank.key}`, { method: "DELETE" });
      toast({
        message: t(bank.built_in ? "banks.resetDone" : "banks.deleted", { name: bank.name }),
        tone: "success",
      });
      setRemoving(null);
      void qc.invalidateQueries({ queryKey: KEY });
    } catch (e) {
      setRemoveErr(apiErrorMessage(e, t("banks.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Banks")}
        tip={t("banks.subtitle")}
        actions={(
          <Button perm="sa_banks.create" onClick={() => setEditing("new")}>
            {t("banks.add")}
          </Button>
        )}
      />
      {list.isError && (
        <ErrorState
          message={apiErrorMessage(list.error, t("banks.loadFailed"))}
          onRetry={() => { void list.refetch(); }}
        />
      )}
      <Section>
        {rows.length === 0 ? (
          <Empty>{t("banks.none")}</Empty>
        ) : (
          <Table>
            <thead>
              <tr>
                <th style={thStyle}>{t("banks.colName")}</th>
                <th style={thStyle}>{t("banks.colAccounts")}</th>
                <th style={thStyle}>{t("banks.colRules")}</th>
                <th style={thStyle}>{t("banks.colStores")}</th>
                <th style={thStyle} aria-label={t("common.actions")} />
              </tr>
            </thead>
            <tbody>
              {rows.map((b) => (
                <tr key={b.key}>
                  <td style={tdStyle}>
                    <span className={styles.name}>{b.name}</span>{" "}
                    {b.built_in && (
                      <Pill tone={b.edited ? "warning" : "neutral"}>
                        {t(b.edited ? "banks.builtInEdited" : "banks.builtIn")}
                      </Pill>
                    )}
                  </td>
                  <td style={tdStyle}>{b.accounts.join(", ")}</td>
                  <td style={tdStyle}>{b.rules.length}</td>
                  <td style={tdStyle}>{b.stores}</td>
                  <td style={tdStyle}>
                    <RowActions actions={[
                      { label: t("common.edit"), perm: "sa_banks.update", onClick: () => setEditing(b) },
                      ...(b.built_in && !b.edited ? [] : [{
                        label: t(b.built_in ? "banks.reset" : "common.delete"),
                        perm: "sa_banks.delete",
                        tone: "danger" as const,
                        onClick: () => { setRemoveErr(null); setRemoving(b); },
                      }]),
                    ]} />
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Section>

      {editing && (
        <BankForm
          bank={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(name) => {
            setEditing(null);
            toast({ message: t("banks.saved", { name }), tone: "success" });
            void qc.invalidateQueries({ queryKey: KEY });
          }}
        />
      )}
      <ConfirmDialog
        open={removing != null}
        title={t(removing?.built_in ? "banks.resetTitle" : "banks.deleteTitle", {
          name: removing?.name ?? "",
        })}
        message={t(removing?.built_in ? "banks.resetBody" : "banks.deleteBody")}
        confirmLabel={t(removing?.built_in ? "banks.reset" : "common.delete")}
        confirmTone="danger"
        busy={busy}
        error={removeErr}
        onConfirm={() => { if (removing) void onRemove(removing); }}
        onCancel={() => setRemoving(null)}
      />
    </PageShell>
  );
}

function lines(text: string): string[] {
  return text.split("\n").map((s) => s.trim()).filter(Boolean);
}

/** Add or edit a bank, in a popup: its name, the accounts a store
 *  connects, how a move between its own accounts reads, and its rules
 *  (the words on a bank line that make it the bank's charge). */
function BankForm({
  bank, onClose, onSaved,
}: {
  bank: Bank | null;
  onClose: () => void;
  onSaved: (name: string) => void;
}) {
  const [name, setName] = useState(bank?.name ?? "");
  const [accounts, setAccounts] = useState((bank?.accounts ?? ["MSB account"]).join("\n"));
  const [transfer, setTransfer] = useState((bank?.transfer_words ?? []).join("\n"));
  const [rules, setRules] = useState<RuleDraft[]>(
    (bank?.rules ?? []).map((r) => ({ words: r.words, msb_only: r.msb_only ?? false })),
  );
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  function setRule(i: number, patch: Partial<RuleDraft>) {
    setRules((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const json = {
        name,
        accounts: lines(accounts),
        transfer_words: lines(transfer),
        rules: rules.filter((r) => r.words.trim() !== ""),
      };
      const res = await api<{ bank: Bank }>(bank ? `${URL}/${bank.key}` : URL, {
        method: bank ? "PUT" : "POST", json,
      });
      onSaved(res.bank.name);
    } catch (e2) {
      setErr(apiErrorMessage(e2, t("banks.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy} size="lg"
      title={bank ? t("banks.editTitle", { name: bank.name }) : t("banks.add")}
    >
      <form onSubmit={onSubmit} className="ds-form">
        {err && <Alert tone="error">{err}</Alert>}
        <Field label={t("banks.colName")} required>
          <Input value={name} maxLength={120} autoFocus onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("banks.accounts")} hint={t("banks.accountsHint")} required>
          <Textarea rows={2} value={accounts} onChange={(e) => setAccounts(e.target.value)} />
        </Field>
        <Field label={t("banks.transfer")} hint={t("banks.transferHint")} tip={t("banks.transferTip")}>
          <Textarea rows={2} value={transfer} onChange={(e) => setTransfer(e.target.value)} />
        </Field>
        <fieldset className={styles.rulesBox}>
          <legend className={styles.legend}>
            {tn("banks.rulesCount", rules.length)}
            <InfoTip text={t("banks.rulesHint")} />
          </legend>
          <div className={styles.rules}>
            {rules.map((r, i) => (
              <div key={i} className={styles.rule}>
                <Input
                  value={r.words}
                  maxLength={120}
                  placeholder={t("banks.rulePh")}
                  aria-label={t("banks.ruleWords", { n: i + 1 })}
                  onChange={(e) => setRule(i, { words: e.target.value })}
                />
                <Checkbox checked={r.msb_only} onChange={(v) => setRule(i, { msb_only: v })}>
                  {t("banks.msbOnly")}
                </Checkbox>
                <Button
                  type="button" tone="ghost" size="sm"
                  aria-label={t("banks.removeRule", { n: i + 1 })}
                  onClick={() => setRules((rs) => rs.filter((_, j) => j !== i))}
                >
                  {t("banks.remove")}
                </Button>
              </div>
            ))}
            <div>
              <Button
                type="button" tone="secondary" size="sm"
                onClick={() => setRules((rs) => [...rs, { words: "", msb_only: false }])}
              >
                {t("banks.addRule")}
              </Button>
            </div>
          </div>
        </fieldset>
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" tone="primary" disabled={busy || name.trim().length < 2}>
            {busy ? t("common.saving") : t("common.save")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

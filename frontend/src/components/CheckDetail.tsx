// One check, opened from any list of checks: its pictures, what was
// typed and paid, and everything this person may do with it (correct
// it, delete it for good, mark it bad, void it the same day). One
// place, so a row in a list carries a single "Open".
// Rules: api/Modules/CheckCashing/INVARIANTS.md ("Correct and delete").

import { useState, type FormEvent, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  BAD_CHECK_STATUS_TONES, CHECK_STATUS_TONES, checkStatusLabel, deleteCheck, updateCheck,
  voidCheck, type CashedCheckRow,
} from "../api/checkCashing";
import { BadCheckModal, ReportBadCheckDialog } from "./BadCheck";
import { CheckPartyPicker } from "./CheckPartyPicker";
import { PictureView } from "./CheckPictures";
import pictureStyles from "./CheckPictures.module.css";
import {
  Alert, AppLink, Button, ConfirmDelete, ConfirmDialog, DateInput, Field, Input, Modal,
  ModalActions, MoneyInput, Pill, useToast,
} from "./ui";
import { useT } from "../i18n";
import { apiErrorMessage } from "../lib/api";
import { formatDate, formatDateTime } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import styles from "../routes/CheckCashing.module.css";

type Doing = "edit" | "delete" | "void" | "bad" | "viewBad" | null;

export function CheckStatusPills({ row }: { row: CashedCheckRow }) {
  const t = useT();
  return (
    <>
      <Pill tone={CHECK_STATUS_TONES[row.status] ?? "neutral"}>{checkStatusLabel(row.status)}</Pill>
      {row.approved && <Pill tone="info">{t("checkCashing.approvedPill")}</Pill>}
      {row.bad_check && (
        <Pill tone={BAD_CHECK_STATUS_TONES[row.bad_check.status] ?? "neutral"}>
          {t("checkCashing.badCheckPill")}
          {row.bad_check.status === "open" && ` · ${t("checkCashing.badCheckOwes", {
            amount: fmtMoney2(row.bad_check.balance),
          })}`}
        </Pill>
      )}
    </>
  );
}

export function CheckDetailModal({ row, onClose }: {
  row: CashedCheckRow | null;
  onClose: () => void;
}) {
  const t = useT();
  const queryClient = useQueryClient();
  const [doing, setDoing] = useState<Doing>(null);
  const back = () => setDoing(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["check-cashing"] });

  /** The check changed: the row this popup shows is old. */
  function finish() {
    setDoing(null);
    onClose();
  }

  return (
    <>
      <Modal
        open={row != null && doing == null} onClose={onClose} size="lg"
        title={row ? t("checkCashing.picturesOf", {
          amount: fmtMoney2(row.amount), name: row.company_name,
        }) : ""}
        actions={row && (
          <>
            {row.can_delete && (
              <Button type="button" tone="danger" onClick={() => setDoing("delete")}>
                {t("common.delete")}
              </Button>
            )}
            {row.can_void && (
              <Button type="button" tone="secondary" onClick={() => setDoing("void")}>
                {t("checkCashing.void")}
              </Button>
            )}
            {row.can_report_bad && (
              <Button type="button" tone="secondary" onClick={() => setDoing("bad")}>
                {t("checkCashing.reportBad")}
              </Button>
            )}
            {row.bad_check && (
              <Button type="button" tone="secondary" onClick={() => setDoing("viewBad")}>
                {t("checkCashing.viewBadCheck")}
              </Button>
            )}
            {row.can_edit && (
              <Button type="button" tone="secondary" onClick={() => setDoing("edit")}>
                {t("common.edit")}
              </Button>
            )}
            <Button type="button" tone="secondary" onClick={onClose}>{t("common.close")}</Button>
          </>
        )}
      >
        {row && <CheckFacts row={row} />}
      </Modal>
      {row && doing === "edit" && (
        <EditCheckModal row={row} onClose={back} onSaved={finish} />
      )}
      <ConfirmDelete
        item={doing === "delete" ? row : null}
        title={() => t("checkCashing.deleteCheckTitle")}
        message={(r) => t("checkCashing.deleteCheckMessage", {
          amount: fmtMoney2(r.amount), name: r.customer_name, date: formatDate(r.store_day),
        })}
        run={async (r) => { await deleteCheck(r.id); void refresh(); }}
        done={() => t("checkCashing.checkDeleted")}
        failed={t("checkCashing.deleteFailed")}
        onDone={finish}
        onClose={back}
      />
      <VoidCheckDialog
        check={doing === "void" ? row : null} onClose={back} onVoided={finish}
      />
      <ReportBadCheckDialog
        check={doing === "bad" ? row : null} onClose={back} onSaved={finish}
      />
      <BadCheckModal
        id={doing === "viewBad" ? row?.bad_check?.id ?? null : null} onClose={finish}
      />
    </>
  );
}

function CheckFacts({ row }: { row: CashedCheckRow }) {
  const t = useT();
  const facts: Array<[string, ReactNode]> = [
    [t("checkCashing.status"), (
      <span className={styles.statusCell}><CheckStatusPills row={row} /></span>
    )],
    [t("checkCashing.customer"), (
      <AppLink to={`/check-cashing/customers/${row.customer_id}`}>{row.customer_name}</AppLink>
    )],
    [t("checkCashing.company"), (
      <AppLink to={`/check-cashing/companies/${row.company_id}`}>{row.company_name}</AppLink>
    )],
    [t("checkCashing.checkNumber"), row.check_number],
    [t("checkCashing.checkDate"), row.check_date && formatDate(row.check_date)],
    [t("checkCashing.checkAmount"), fmtMoney2(row.amount)],
  ];
  if (row.status === "cashed") {
    facts.push(
      [t("checkCashing.fee"), fmtMoney2(row.fee)],
      [t("checkCashing.colCash"), fmtMoney2(row.cash)],
    );
  }
  facts.push(
    [t("checkCashing.why"), row.status === "declined" ? row.reason : row.void_reason],
    [t("checkCashing.colDay"), [
      row.created_at ? formatDateTime(row.created_at) : formatDate(row.store_day),
      row.store_name, row.cashier_name,
    ].filter(Boolean).join(" · ")],
    [t("checkCashing.ofacListOf"), row.ofac_list_at && formatDateTime(row.ofac_list_at)],
  );
  return (
    <div className={styles.reviewStack}>
      <dl className={styles.factList}>
        {facts.filter(([, value]) => value).map(([label, value]) => (
          <div key={label} className={styles.fact}><dt>{label}</dt><dd>{value}</dd></div>
        ))}
      </dl>
      {(row.front_picture_id != null || row.back_picture_id != null) && (
        <div className={pictureStyles.stack}>
          {row.front_picture_id != null && (
            <PictureView id={row.front_picture_id} label={t("checkCashing.checkFront")} size="large" />
          )}
          {row.back_picture_id != null && (
            <PictureView id={row.back_picture_id} label={t("checkCashing.checkBack")} size="large" />
          )}
        </div>
      )}
    </div>
  );
}

function VoidCheckDialog({ check, onClose, onVoided }: {
  check: CashedCheckRow | null;
  onClose: () => void;
  onVoided: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    if (!check) return;
    if (!reason.trim()) { setError(t("checkCashing.voidNeedsReason")); return; }
    setBusy(true); setError(null);
    try {
      await voidCheck(check.id, reason.trim());
      void queryClient.invalidateQueries({ queryKey: ["check-cashing"] });
      toast({ message: t("checkCashing.voided"), tone: "success" });
      setReason("");
      onVoided();
    } catch (err) {
      setError(apiErrorMessage(err, t("checkCashing.voidFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <ConfirmDialog
      open={check != null}
      title={t("checkCashing.voidTitle")}
      message={check ? (
        <>
          <p className={styles.note}>
            {t("checkCashing.voidMessage", {
              amount: fmtMoney2(check.amount), name: check.customer_name,
            })}
          </p>
          <Field label={t("checkCashing.voidReason")}>
            <Input
              type="text" maxLength={255} autoFocus
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
        </>
      ) : ""}
      confirmLabel={t("checkCashing.void")}
      confirmTone="danger"
      busy={busy}
      error={error}
      onConfirm={() => { void confirm(); }}
      onCancel={() => { setReason(""); setError(null); onClose(); }}
    />
  );
}

interface Party { id: number; name: string }

/** Correct a check. Mounted only while open, so it starts from the
 *  check as it is. */
function EditCheckModal({ row, onClose, onSaved }: {
  row: CashedCheckRow;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [customer, setCustomer] = useState<Party>({ id: row.customer_id, name: row.customer_name });
  const [company, setCompany] = useState<Party>({ id: row.company_id, name: row.company_name });
  const [number, setNumber] = useState(row.check_number);
  const [date, setDate] = useState(row.check_date ?? "");
  const [amount, setAmount] = useState(row.amount);
  const [fee, setFee] = useState(row.fee);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const paid = row.status !== "declined";
  const feeTooHigh = paid && fee > amount;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await updateCheck(row.id, {
        customer_id: customer.id, company_id: company.id, check_number: number.trim(),
        check_date: date || null, amount, fee: paid ? fee : 0,
      });
      void queryClient.invalidateQueries({ queryKey: ["check-cashing"] });
      toast({ message: t("checkCashing.checkSaved"), tone: "success" });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("checkCashing.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={t("checkCashing.editCheck")} size="lg" disabled={busy}>
      <form className="ds-form" onSubmit={(e) => { void onSubmit(e); }}>
        <div className={styles.fieldGrid}>
          <PartyChoice
            kind="customers" label={t("checkCashing.customer")} value={customer} onChange={setCustomer}
          />
          <PartyChoice
            kind="companies" label={t("checkCashing.company")} value={company} onChange={setCompany}
          />
        </div>
        <div className={styles.fieldGrid}>
          <Field label={t("checkCashing.checkNumber")}>
            <Input type="text" maxLength={20} value={number} onChange={(e) => setNumber(e.target.value)} />
          </Field>
          <Field label={t("checkCashing.checkDate")}>
            <DateInput value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label={t("checkCashing.checkAmount")}>
            <MoneyInput
              value={amount} onChange={setAmount} fullWidth
              aria-label={t("checkCashing.checkAmount")}
            />
          </Field>
          {paid && (
            <Field label={t("checkCashing.fee")}>
              <MoneyInput
                value={fee} onChange={setFee} fullWidth aria-label={t("checkCashing.fee")}
                error={feeTooHigh ? t("checkCashing.feeTooHigh") : undefined}
              />
            </Field>
          )}
        </div>
        {paid && (
          <p className={styles.note}>
            {t("checkCashing.editCheckCash", {
              was: fmtMoney2(row.cash), now: fmtMoney2(Math.max(0, amount - fee)),
            })}
          </p>
        )}
        {error && <Alert tone="error">{error}</Alert>}
        <ModalActions>
          <Button type="button" tone="secondary" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy || amount <= 0 || feeTooHigh}>
            {t("common.saveChanges")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

function PartyChoice({ kind, label, value, onChange }: {
  kind: "customers" | "companies";
  label: string;
  value: Party;
  onChange: (next: Party) => void;
}) {
  const t = useT();
  const [changing, setChanging] = useState(false);
  if (changing) {
    return (
      <div>
        <CheckPartyPicker
          kind={kind} autoFocus
          onPick={(id, name) => { onChange({ id, name }); setChanging(false); }}
        />
        <Button type="button" tone="ghost" size="sm" onClick={() => setChanging(false)}>
          {t("checkCashing.keepParty", { name: value.name })}
        </Button>
      </div>
    );
  }
  return (
    <div>
      <div className={styles.muted}>{label}</div>
      <div className={styles.chosenHead}>
        <strong className={styles.name}>{value.name}</strong>
        <Button
          type="button" tone="ghost" size="sm" onClick={() => setChanging(true)}
          aria-label={t("checkCashing.changeParty", { name: value.name })}
        >
          {t("checkCashing.change")}
        </Button>
      </div>
    </div>
  );
}

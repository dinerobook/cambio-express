// The OFAC name check (Cash a check and Compliance). When a customer's
// or a company's name looks like one on the Treasury's sanctions list,
// the check stops and a manager compares the two here, one list entry
// at a time. The answers stay on Compliance as the store's record.
// Rules: api/Modules/CheckCashing/INVARIANTS.md ("OFAC").

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  decideOfac, fetchOfacPage, ofacParty, idTypeLabel, OFAC_HOTLINE_PAGE, saveCustomerDob,
  useCheckCompany, useCheckCustomer, useOfac, type CheckReviewItem, type OfacDecisionRow,
  type OfacParty,
} from "../api/checkCashing";
import {
  Alert, AppLink, Button, Card, DataTable, DateInput, Field, Input, Modal, ModalActions, Pill,
  SectionTitle, useToast, type DataColumn,
} from "./ui";
import { useT, type Translate } from "../i18n";
import { apiErrorMessage } from "../lib/api";
import { csvDate, formatDate, formatDateTime } from "../lib/datetime";
import { fmtNumber } from "../lib/formatters";
import type { UrlFilterState } from "../lib/useUrlFilterState";
import styles from "../routes/CheckCashing.module.css";

/** Compare a name with the list entry it brings up, and answer. With
 *  several entries the next one shows after each answer. */
export function OfacCheckDialog({
  item, customerId, companyId, canDecide, canEdit, onClose, onSame,
}: {
  /** The review row, or null while closed. */
  item: CheckReviewItem | null;
  customerId: number | null;
  companyId: number | null;
  canDecide: boolean;
  /** May fill in a missing date of birth. */
  canEdit: boolean;
  onClose: () => void;
  /** Said to be the same: show what to do next. */
  onSame: (party: OfacParty) => void;
}) {
  const t = useT();
  const toast = useToast();
  const queryClient = useQueryClient();
  const party = item ? ofacParty(item.code) : null;
  const customer = useCheckCustomer(customerId ?? undefined).data?.customer;
  const company = useCheckCompany(companyId ?? undefined).data?.company;
  const [note, setNote] = useState("");
  const [dob, setDob] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hit = item?.hits[0];
  const partyId = party === "customer" ? customerId : companyId;
  const confirmed = item?.code.endsWith("_match") ?? false;
  const name = (party === "customer" ? customer?.full_name : company?.name) ?? "";

  function close() {
    setNote(""); setDob(""); setError(null);
    onClose();
  }

  async function run(save: () => Promise<unknown>, done: string) {
    setBusy(true); setError(null);
    try {
      await save();
      await queryClient.invalidateQueries({ queryKey: ["check-cashing"] });
      toast({ message: done, tone: "success" });
      return true;
    } catch (err) {
      setError(apiErrorMessage(err, t("checkCashing.ofacSaveFailed")));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function answer(decision: "same" | "not_same") {
    if (!hit || !party || partyId == null) return;
    const saved = await run(() => decideOfac({
      party, party_id: partyId, entry_uid: hit.uid, decision, note: note.trim(),
    }), t("checkCashing.ofacSaved"));
    if (!saved) return;
    setNote("");
    if (decision === "same") onSame(party);
  }

  return (
    <Modal
      open={hit != null} onClose={() => { if (!busy) close(); }} size="lg" disabled={busy}
      title={t("checkCashing.ofacTitle", { name })}
      actions={(
        <ModalActions>
          <Button type="button" tone="secondary" disabled={busy} onClick={close}>
            {t("common.close")}
          </Button>
          {canDecide && !confirmed && (
            <Button
              type="button" tone="danger" disabled={busy || !note.trim()}
              onClick={() => { void answer("same"); }}
            >
              {t("checkCashing.ofacSame")}
            </Button>
          )}
          {canDecide && (
            <Button
              type="button" disabled={busy || !note.trim()}
              onClick={() => { void answer("not_same"); }}
            >
              {t("checkCashing.ofacNotSame")}
            </Button>
          )}
        </ModalActions>
      )}
    >
      {hit && (
        <div className={styles.reviewStack}>
          {confirmed ? (
            <Alert tone="error">
              {t("checkCashing.ofacStop")}{" "}
              <a href={OFAC_HOTLINE_PAGE} target="_blank" rel="noreferrer">
                {t("checkCashing.ofacHotline")}
              </a>
            </Alert>
          ) : (
            <p className={styles.note}>
              {t("checkCashing.ofacHowTo")}
              {(item?.hits.length ?? 0) > 1 && (
                <> {t("checkCashing.ofacLeft", { count: item?.hits.length ?? 0 })}</>
              )}
            </p>
          )}

          <SectionTitle>
            {t(party === "customer" ? "checkCashing.ofacYourCustomer" : "checkCashing.ofacYourCompany")}
          </SectionTitle>
          <dl className={styles.factList}>
            <dt>{t("checkCashing.name")}</dt><dd>{name || "—"}</dd>
            {party === "customer" && (
              <>
                <dt>{t("checkCashing.dob")}</dt>
                <dd>{customer?.dob ? formatDate(customer.dob) : t("checkCashing.ofacNoDob")}</dd>
                <dt>{t("checkCashing.idTitle")}</dt>
                <dd>
                  {(customer?.ids ?? []).map((i) => (
                    [idTypeLabel(i.id_type), i.id_number, i.issuer].filter(Boolean).join(" · ")
                  )).join("; ") || "—"}
                </dd>
              </>
            )}
            {(party === "customer" ? customer?.address : company?.address) && (
              <>
                <dt>{t("checkCashing.address")}</dt>
                <dd>{party === "customer" ? customer?.address : company?.address}</dd>
              </>
            )}
          </dl>
          {party === "customer" && customer && !customer.dob && canEdit && !confirmed && (
            <>
              <Field label={t("checkCashing.ofacAddDob")} hint={t("checkCashing.ofacAddDobHint")}>
                <DateInput value={dob} disabled={busy} onChange={(e) => setDob(e.target.value)} />
              </Field>
              <div>
                <Button
                  type="button" size="sm" tone="secondary" disabled={busy || !dob}
                  onClick={() => {
                    void run(() => saveCustomerDob(customer, dob), t("checkCashing.ofacDobSaved"));
                  }}
                >
                  {t("common.save")}
                </Button>
              </div>
            </>
          )}

          <SectionTitle>{t("checkCashing.ofacOnList")}</SectionTitle>
          <dl className={styles.factList}>
            <dt>{t("checkCashing.name")}</dt><dd>{hit.name}</dd>
            {hit.aliases.length > 0 && (
              <><dt>{t("checkCashing.ofacAliases")}</dt><dd>{hit.aliases.join("; ")}</dd></>
            )}
            <dt>{t("checkCashing.ofacDetails")}</dt><dd>{hit.remarks || "—"}</dd>
            <dt>{t("checkCashing.ofacProgram")}</dt><dd>{hit.programs || "—"}</dd>
          </dl>

          {canDecide ? (
            <Field label={t("checkCashing.ofacNote")} hint={t("checkCashing.ofacNoteHint")}>
              <Input
                type="text" maxLength={255} value={note} disabled={busy}
                onChange={(e) => setNote(e.target.value)}
              />
            </Field>
          ) : (
            <Alert tone="info">{t("checkCashing.ofacManagerOnly")}</Alert>
          )}
          {error && <Alert tone="error">{error}</Alert>}
        </div>
      )}
    </Modal>
  );
}

function answerLabel(t: Translate, r: OfacDecisionRow): string {
  return t(r.decision === "same" ? "checkCashing.ofacSame" : "checkCashing.ofacNotSame");
}

function answerColumns(t: Translate): DataColumn<OfacDecisionRow>[] {
  return [
    {
      key: "day", header: t("checkCashing.colDay"),
      kind: "date", render: (r) => formatDateTime(r.decided_at),
      csv: (r) => csvDate(r.decided_at),
    },
    {
      key: "party", header: t("checkCashing.ofacChecked"),
      render: (r) => (
        <>
          <span className={styles.name}>{r.party_name}</span>
          {r.party_dob && <div className={styles.muted}>{formatDate(r.party_dob)}</div>}
        </>
      ),
      csv: (r) => r.party_name,
    },
    {
      key: "entry", header: t("checkCashing.ofacOnList"),
      render: (r) => r.entry_name, csv: (r) => r.entry_name,
    },
    {
      key: "answer", header: t("checkCashing.ofacAnswer"),
      render: (r) => (
        <Pill tone={!r.counts ? "neutral" : r.decision === "same" ? "negative" : "success"}>
          {answerLabel(t, r)}
        </Pill>
      ),
      csv: (r) => answerLabel(t, r),
    },
    {
      key: "note", header: t("checkCashing.ofacNote"),
      render: (r) => r.note, csv: (r) => r.note,
    },
    {
      key: "by", header: t("checkCashing.ofacBy"),
      render: (r) => r.decided_by || "—", csv: (r) => r.decided_by,
    },
    {
      key: "store", header: t("checkCashing.colStore"),
      render: (r) => <span className={styles.muted}>{r.store_name || "—"}</span>,
      csv: (r) => r.store_name,
    },
  ];
}

/** Compliance → OFAC: how fresh the list is, and every answer given. */
export function OfacAnswers({ filters }: { filters: UrlFilterState<"q" | "view"> }) {
  const t = useT();
  const q = filters.params.q;
  const { data, isLoading, isError, error, refetch } = useOfac({
    q, page: filters.page, perPage: filters.perPage,
  });
  const s = data?.status;
  return (
    <Card>
      <div className={styles.reviewStack}>
        {s && !s.enabled && (
          <Alert tone="info">
            {t("checkCashing.ofacOff")}{" "}
            <AppLink to="/check-cashing/settings">{t("checkCashing.ofacTurnOn")}</AppLink>
          </Alert>
        )}
        {s?.enabled && !s.ready && <Alert tone="warning">{t("checkCashing.ofacNoList")}</Alert>}
        {s?.enabled && s.ready && (
          <Alert tone={s.stale ? "warning" : "success"}>
            {t(s.stale ? "checkCashing.ofacListOld" : "checkCashing.ofacListLine", {
              count: fmtNumber(s.entry_count), when: formatDateTime(s.checked_at),
            })}
          </Alert>
        )}
        <DataTable
          columns={answerColumns(t)}
          rows={data?.rows}
          rowKey={(r) => r.id}
          controls={filters} search={t("checkCashing.ofacSearch")}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("checkCashing.ofacNone")}
          emptyBody={t("checkCashing.ofacNoneHint")}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
          exportCsv={{
            filename: "ofac-answers",
            fetchPage: (page, perPage) => fetchOfacPage({ q, page, perPage }),
          }}
        />
      </div>
    </Card>
  );
}

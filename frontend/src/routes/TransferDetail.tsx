import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import { deleteTransfer, useTransfer } from "../api/transfers";
import { useSessionStatus } from "../api/account";
import { fmtMoney2 } from "../lib/formatters";
import { formatDate } from "../lib/datetime";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import {
  Button,
  ButtonLink, Card, ConfirmDialog, Empty, ErrorState, PageHeader,
  PageShell, Section, tokens, useToast, InfoList, InfoRow,
} from "../components/ui";
import TransferKindPill from "../components/TransferKindPill";
import {
  isDebitCard, isPayout, serviceLabel, statusLabel, transferWording,
} from "../lib/transferKinds";
import { leftAt } from "../lib/places";
import { PageCrumbs } from "../components/PageCrumbs";
import { PageState } from "../components/PageState";
import { useT } from "../i18n";

// Single-transfer detail page. Backed by /api/v2/transfers/{id}
// — same shape as a row in the list, so the read-only detail
// view here is mostly a labeled flat layout. The legacy
// /transfers/<id>/edit Jinja page handles edits today;
// editing migrates in SPA-N (write-side). Delete (transfers.delete,
// store admins by default) clears a mistaken entry after a confirm.
export default function TransferDetail() {
  const t = useT();
  const receiptOn = useSessionStatus().data?.features?.includes("transfer_receipt") ?? false;
  const params = useParams<{ id: string }>();
  const id = params.id ? Number(params.id) : undefined;
  const identity = getCurrentIdentity();
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const { data, isLoading, isError, error, refetch } = useTransfer(id);
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function doDelete(transferId: number) {
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteTransfer(transferId);
      await queryClient.invalidateQueries({ queryKey: ["transfers"] });
      toast({ message: t("transfer.deleted"), tone: "success" });
      navigate(leftAt("/transfers"), { replace: true });
    } catch (err) {
      setDeleteError(apiErrorMessage(err, t("transfer.deleteFailed")));
      setDeleting(false);
    }
  }

  const title = Number.isNaN(id) ? t("transfer.word") : t("transfer.number", { id: String(id) });
  const page = { maxWidth: "52rem", current: title, title };

  if (Number.isNaN(id)) {
    return (
      <PageState {...page}>
        <Empty>{t("transfer.invalidId")}</Empty>
      </PageState>
    );
  }

  if (identity?.store_id == null) {
    return (
      <PageState {...page}>
        <Empty>{t("transfer.detailSignIn")}</Empty>
      </PageState>
    );
  }

  if (isLoading) {
    return (
      <PageState {...page} />
    );
  }

  if (isError) {
    return (
      <PageState {...page}>
        <ErrorState
          message={apiErrorMessage(error, t("transfer.loadFailed"))}
          onRetry={() => { void refetch(); }}
        />
      </PageState>
    );
  }

  if (!data) return null;
  const row = data.transfer;
  const words = transferWording(row.service_type);

  return (
    <PageShell maxWidth="52rem">
      <PageCrumbs current={t("transfer.number", { id: String(id) })} />


      <PageHeader
        title={t("transfer.number", { id: row.id })}
        subtitle={(
          <span style={{ fontFamily: tokens.fontMono }}>
            {formatDate(row.send_date)} · {row.company} · {serviceLabel(row.service_type)}{" "}
            <TransferKindPill
              serviceType={row.service_type}
              paymentMethod={row.payment_method}
            />
          </span>
        )}
        actions={(
          <>
            {receiptOn && (
              <ButtonLink to={`/transfers/${row.id}/receipt`} tone="secondary">
                {t("transfer.printReceipt")}
              </ButtonLink>
            )}
            <ButtonLink to={`/transfers/${row.id}/edit`} tone="secondary">
              {t("transfer.edit")}
            </ButtonLink>
            <Button
              tone="danger" perm="transfers.delete"
              onClick={() => { setDeleteError(null); setConfirming(true); }}
            >
              {t("transfer.delete")}
            </Button>
          </>
        )}
      />

      <Section title={words.customer}>
        <Card padding="1.25rem 1.5rem">
          <InfoList>
            <InfoRow label={t("transfer.name")} value={row.sender_name || "—"} />
          </InfoList>
        </Card>
      </Section>

      <Section title={words.other}>
        <Card padding="1.25rem 1.5rem">
          <InfoList>
            <InfoRow label={t("transfer.name")} value={row.recipient_name || "—"} />
            <InfoRow label={words.country} value={row.country || "—"} />
          </InfoList>
        </Card>
      </Section>

      <Section title={t("transfer.amounts")}>
        <Card padding="1.25rem 1.5rem">
          <InfoList>
            <InfoRow label={words.amount} value={fmtMoney2(row.send_amount)} mono />
            {!isPayout(row.service_type) && (
              <>
                <InfoRow label={t("transfer.fee")} value={fmtMoney2(row.fee)} mono />
                <InfoRow label={t("transfer.federalTax")} value={fmtMoney2(row.federal_tax)} mono />
                <InfoRow
                  label={t("transfer.paidBy")}
                  value={isDebitCard(row.payment_method) ? t("transfer.debitCard") : t("transfer.cash")}
                />
              </>
            )}
            <InfoRow
              label={words.total}
              value={fmtMoney2(row.total_collected)}
              emphasis
            />
          </InfoList>
        </Card>
      </Section>

      <Section title={t("transfer.statusRefs")}>
        <Card padding="1.25rem 1.5rem">
          <InfoList>
            <InfoRow label={t("transfer.status")} value={statusLabel(row.status)} />
            <InfoRow label={t("transfer.confirmNumber")} value={row.confirm_number || "—"} mono />
            <InfoRow label={t("transfer.batchId")} value={row.batch_id || "—"} mono />
            <InfoRow label={t("transfer.employee")} value={row.employee_name || "—"} />
          </InfoList>
        </Card>
      </Section>

      <ConfirmDialog
        open={confirming}
        title={t("transfer.deleteTitle", { id: row.id })}
        message={t("transfer.deleteMessage", {
          sender: row.sender_name || "?",
          recipient: row.recipient_name || "?",
          amount: fmtMoney2(row.total_collected),
          date: formatDate(row.send_date),
        })}
        confirmLabel={t("transfer.deleteConfirm")}
        confirmTone="danger"
        busy={deleting}
        error={deleteError}
        onConfirm={() => { void doDelete(row.id); }}
        onCancel={() => setConfirming(false)}
      />
    </PageShell>
  );
}


import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  useDiscounts,
  toggleDiscount,
  type DiscountCodeRow,
} from "../api/featureFlags";
import { apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { formatDate } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import {
  Button,
  Card,
  ConfirmDialog,
  DataTable,
  PageHeader,
  PageShell,
  Pill,
  useToast,
  type DataColumn,
} from "../components/ui";
import { BillingTabs } from "../components/SuperadminTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import styles from "./SuperadminDiscounts.module.css";
import { t as translate, tn, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

/** Stripe's duration words; one Stripe adds later shows as sent. */
const DURATION: Record<string, MessageKey> = {
  once: "saDisc.duration.once",
  forever: "saDisc.duration.forever",
  repeating: "saDisc.duration.repeating",
};

/** "20% off" / "$5.00 off" in the reader's language. */
function valueLabel(r: DiscountCodeRow): string {
  if (r.percent_off) return translate("saDisc.percentOff", { percent: r.percent_off });
  if (r.amount_off_cents) {
    return translate("saDisc.amountOff", { amount: fmtMoney2(r.amount_off_cents / 100) });
  }
  return "—";
}

export default function SuperadminDiscounts() {
  const t = useT();
  const { data, isLoading, isError, error, refetch } = useDiscounts();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  // Turning a code off asks first: customers stop being able to use it.
  const [turningOff, setTurningOff] = useState<DiscountCodeRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [offError, setOffError] = useState<string | null>(null);

  async function setActive(row: DiscountCodeRow, active: boolean) {
    await toggleDiscount(row.id, active);
    void qc.invalidateQueries({ queryKey: ["superadmin"] });
    toast({
      message: t(active ? "saDisc.toggledOn" : "saDisc.toggledOff", { code: row.code }),
      tone: "success",
    });
  }

  async function handleToggle(row: DiscountCodeRow) {
    if (row.is_active) {
      setOffError(null);
      setTurningOff(row);
      return;
    }
    try {
      await setActive(row, true);
    } catch (err) {
      toastApiError(err, t("saDisc.toggleFailed"));
    }
  }

  async function confirmOff() {
    if (turningOff == null) return;
    setBusy(true);
    try {
      await setActive(turningOff, false);
      setTurningOff(null);
    } catch (err) {
      setOffError(apiErrorMessage(err, t("saDisc.toggleFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell gap="1.25rem">
      <PageCrumbs under="/superadmin/billing" current={t("saTabs.discounts")} />
      <PageHeader
        title={navWord("Billing")}
        subtitle={t("saDisc.subtitle")}
      />
      <BillingTabs />

      <Card>
        <DataTable
          columns={discountColumns(handleToggle)}
          rows={data?.rows}
          rowKey={(row) => row.id}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          errorMessage={t("saDisc.loadFailed")}
          emptyTitle={t("saDisc.emptyTitle")}
          emptyBody={t("saDisc.emptyBody")}
          page={data && {
            page: 1, totalPages: 1, total: data.total, onPage: () => {},
            leading: (
              <span className={styles.note}>
                {t("saDisc.stripeNote")}
              </span>
            ),
          }}
        />
      </Card>

      <ConfirmDialog
        open={turningOff != null}
        title={turningOff ? t("saDisc.disableTitle", { code: turningOff.code }) : ""}
        message={turningOff ? t("saDisc.disableBody", { code: turningOff.code }) : ""}
        confirmLabel={t("saDisc.disable")}
        confirmTone="danger"
        busy={busy}
        error={offError}
        onConfirm={() => { void confirmOff(); }}
        onCancel={() => setTurningOff(null)}
      />
    </PageShell>
  );
}

/** The saved discount codes as the kit ``<DataTable>``. */
function discountColumns(
  onToggle: (row: DiscountCodeRow) => Promise<void>,
): DataColumn<DiscountCodeRow>[] {
  const t = translate;
  return [
    { key: "code", header: t("saDisc.colCode"), render: (r) => <span className={styles.code}>{r.code}</span> },
    { key: "value", header: t("saDisc.colValue"), render: (r) => valueLabel(r) },
    {
      key: "duration", header: t("saDisc.colDuration"),
      render: (r) => (
        <span className={styles.small}>
          {r.duration === "repeating" && r.duration_in_months
            ? tn("saDisc.months", r.duration_in_months)
            : Object.hasOwn(DURATION, r.duration) ? t(DURATION[r.duration]) : r.duration}
        </span>
      ),
    },
    {
      key: "redeemed", header: t("saDisc.colRedeemed"),
      render: (r) => (
        <span className="ds-mono">
          {r.redeemed_count}
          {r.max_redemptions != null && (
            <span className="ds-muted">{" "}/ {r.max_redemptions}</span>
          )}
        </span>
      ),
    },
    {
      key: "expires", header: t("saDisc.colExpires"),
      render: (r) => <span className={styles.expires}>{formatDate(r.expires_at)}</span>,
    },
    {
      key: "status", header: t("common.status"),
      render: (r) => (r.is_redeemable ? (
        <Pill tone="accent">{t("saDisc.redeemable")}</Pill>
      ) : r.is_active ? (
        <Pill tone="warning">{t("saDisc.capped")}</Pill>
      ) : (
        <Pill tone="neutral">{t("saDisc.disabled")}</Pill>
      )),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <Button
          size="sm" tone="secondary" perm="sa_discounts.update"
          onClick={() => { void onToggle(r); }}
        >
          {r.is_active ? t("saDisc.disable") : t("saDisc.enable")}
        </Button>
      ),
    },
  ];
}

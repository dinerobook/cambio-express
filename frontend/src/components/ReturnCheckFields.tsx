import { batchName, type ReturnCheckWriteBody } from "../api/returnChecks";
import { formatDate } from "../lib/datetime";
import type { useBatchChoices } from "../lib/returnCheckDraft";
import {
  DateInput, Field, Input, MoneyInput, Select, Textarea,
} from "./ui";
import { PartyNameInput } from "./PartyNameInput";
import { useT } from "../i18n";
import styles from "./ReturnCheckFields.module.css";

// A returned check's details, shared by the Add returned check popup
// (ReturnCheckFormModal) and the check's own page (ReturnCheckForm).
// The body, the "can save" rule and the batch choices they share live
// in lib/returnCheckDraft.ts (UI-STANDARDS §6).

type Batch = ReturnType<typeof useBatchChoices>["options"][number];

export function ReturnCheckFields({
  form, set, field, options,
}: {
  form: ReturnCheckWriteBody;
  set: <K extends keyof ReturnCheckWriteBody>(key: K, value: ReturnCheckWriteBody[K]) => void;
  /** The field the server refused, highlighted. */
  field: string | null;
  options: Batch[];
}) {
  const t = useT();
  return (
    <>
      <div className={styles.fieldGrid}>
        <Field label={t("returnCheck.batchOptional")} hint={t("returnCheck.batchPickHint")}>
          <Select
            value={form.batch_id != null ? String(form.batch_id) : ""}
            onChange={(e) => set("batch_id", e.target.value ? Number(e.target.value) : null)}
          >
            <option value="">{t("returnCheck.noBatch")}</option>
            {options.map((b) => (
              <option key={b.id} value={String(b.id)}>{batchName(b, formatDate)}</option>
            ))}
          </Select>
        </Field>
        {/* A check in a batch came back on the batch's day: the
            date field gives way to it (a field that does not
            apply disappears). */}
        {form.batch_id == null && (
          <Field label={t("returnCheck.bouncedOn")} highlight={field === "bounced_on"}>
            <DateInput required
              value={form.bounced_on}
              onChange={(e) => set("bounced_on", e.target.value)} />
          </Field>
        )}
        <Field label={t("returnCheck.customerName")} highlight={field === "customer_name"}>
          <PartyNameInput by="customer" required
            value={form.customer_name}
            onChange={(v) => set("customer_name", v)} />
        </Field>
        <Field label={t("returnCheck.companyName")} highlight={field === "company_name"}>
          <PartyNameInput by="company" required
            value={form.company_name}
            onChange={(v) => set("company_name", v)} />
        </Field>
        <Field label={t("returnCheck.checkNumber")}>
          <Input type="text"
            value={form.check_number ?? ""}
            onChange={(e) => set("check_number", e.target.value)} />
        </Field>
        <Field label={t("returnCheck.payerBank")}>
          <Input type="text"
            value={form.payer_bank ?? ""}
            onChange={(e) => set("payer_bank", e.target.value)} />
        </Field>
        <Field label={t("returnCheck.routingOptional")} highlight={field === "routing_number"}>
          <Input type="text" inputMode="numeric" maxLength={9}
            value={form.routing_number ?? ""}
            onChange={(e) => set("routing_number", e.target.value.replace(/\D+/g, ""))} />
        </Field>
        <Field label={t("returnCheck.accountOptional")} highlight={field === "account_number"}>
          <Input type="text" inputMode="numeric" maxLength={20}
            value={form.account_number ?? ""}
            onChange={(e) => set("account_number", e.target.value.replace(/\D+/g, ""))} />
        </Field>
        <MoneyInput
          label={t("dash.amount")}
          value={form.amount}
          onChange={(v) => set("amount", v)}
          error={field === "amount" ? t("returnCheck.invalidAmount") : undefined}
        />
        <MoneyInput
          label={t("returnCheck.feeOptional")}
          value={form.return_check_fee ?? 0}
          onChange={(v) => set("return_check_fee", v)}
          error={field === "return_check_fee" ? t("returnCheck.invalidFee") : undefined}
        />
      </div>
      <Field label={t("batch.notes")}>
        <Textarea
          value={form.notes ?? ""}
          onChange={(e) => set("notes", e.target.value)}
          rows={3}
        />
      </Field>
    </>
  );
}

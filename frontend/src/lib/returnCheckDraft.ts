import {
  useReturnCheckBatch,
  useReturnCheckBatches,
  type ReturnCheckWriteBody,
} from "../api/returnChecks";
import { ApiError } from "./api";
import { todayIso } from "./datetime";

// What the Add returned check popup and the check's own page share
// besides the fields (components/ReturnCheckFields.tsx): the blank
// check, the batch choices, the request body, the "can save" rule and
// the field a refusal names.

type Batch = NonNullable<ReturnType<typeof useReturnCheckBatch>["data"]>["batch"];

/** A blank check, dated today, in `batchId` when one is given. */
export function emptyReturnCheck(batchId: number | null): ReturnCheckWriteBody {
  return {
    bounced_on:       todayIso(),
    customer_name:    "",
    company_name:     "",
    check_number:     "",
    payer_bank:       "",
    amount:           0,
    return_check_fee: 0,
    notes:            "",
    batch_id:         batchId,
    routing_number:   "",
    account_number:   "",
  };
}

/** The batch picker's choices: the store's latest batches, plus the
 *  check's own batch when it is older than that page. `picked` is the
 *  chosen batch once it has loaded. */
export function useBatchChoices(batchId: number | null | undefined): {
  options: Batch[];
  picked: Batch | undefined;
} {
  const batches = useReturnCheckBatches({ perPage: 100 });
  const own = useReturnCheckBatch(batchId ?? undefined);
  const options = [...(batches.data?.rows ?? [])];
  const picked = own.data?.batch;
  if (picked && !options.some((b) => b.id === picked.id)) options.unshift(picked);
  return { options, picked };
}

/** The request body. In a batch, the server dates the check with the
 *  batch's day. */
export function returnCheckBody(
  form: ReturnCheckWriteBody, picked: Batch | undefined,
): ReturnCheckWriteBody {
  const day = form.batch_id != null && picked ? picked.returned_on : form.bounced_on;
  return {
    ...form,
    bounced_on: day,
    amount: Number(form.amount) || 0,
    return_check_fee: Number(form.return_check_fee) || 0,
  };
}

/** Save is offered once the customer, the company and a day (or a
 *  loaded batch) are there. */
export function canSaveReturnCheck(
  form: ReturnCheckWriteBody, picked: Batch | undefined,
): boolean {
  return Boolean(form.customer_name && form.company_name
    && (form.batch_id == null ? form.bounced_on : picked));
}

/** The field a 4xx answer names (`{detail: {field}}`), to highlight. */
export function errorField(err: unknown): string | null {
  if (!(err instanceof ApiError)) return null;
  const body = err.body;
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as Record<string, unknown>).detail;
    if (d && typeof d === "object" && "field" in (d as Record<string, unknown>)) {
      return String((d as Record<string, unknown>).field);
    }
  }
  return null;
}

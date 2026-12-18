import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { AddressFields } from "./AddressFields";
import {
  ADDRESS_KEYS, addressBody, addressErrors, addressOf, EMPTY_ADDRESS,
  type AddressParts,
} from "../lib/address";
import { useQueryClient } from "@tanstack/react-query";

import {
  createSuperadminStore,
  updateSuperadminStore,
  useSuperadminStore,
  type SuperadminStoreCreateBody,
  type SuperadminStoreUpdateBody,
} from "../api/superadmin";
import { planLabel } from "../api/billing";
import { ApiError, apiErrorMessage } from "../lib/api";
import { BUSINESS_TYPE_OPTIONS } from "../lib/businessTypes";
import { firstError, zEmailOptional, zPhoneOptional } from "../lib/validators";
import {
  Alert, Button, ErrorState, Field, Input, Loading, Modal, ModalActions,
  PhoneField, Select, useToast,
} from "./ui";
import { useT } from "../i18n";
import { LoginFields } from "./LoginFields";
import {
  EMPTY_LOGIN, loginFieldErrors, serverFieldErrors, type LoginFieldKey, type LoginFieldValues,
} from "../lib/loginFields";
import styles from "./StoreFormModal.module.css";

// The platform's Add store / Edit store popup (owner, 2026-12-03: a
// short form is a popup on the page that lists the thing, never a page
// of its own; UI-STANDARDS §2 "Popup or page"). Stores opens it to add,
// a store's page opens it to edit. Field errors mirror the endpoint's
// 409 `{detail: {field, message}}` and 422 array shapes.
//
// Mount it only while open: each open starts from a fresh form.

const PLAN_OPTIONS = ["trial", "basic", "pro", "inactive"];
// The server names the first Admin's fields admin_*, and the store's
// own address parts plainly; the form keeps the store's as store_* so
// the two addresses never swap errors.
const ADMIN_FIELD: Record<string, string> = {
  admin_name: "full_name", admin_email: "email", admin_phone: "phone",
  admin_password: "password",
  ...Object.fromEntries(ADDRESS_KEYS.map((k) => [`admin_${k}`, k])),
  ...Object.fromEntries(ADDRESS_KEYS.map((k) => [k, `store_${k}`])),
  email: "store_email", phone: "store_phone",
};
const LOGIN_KEYS: LoginFieldKey[] = ["full_name", "email", "phone", "password", ...ADDRESS_KEYS];
const WIDE = { gridColumn: "1 / -1" } as const;

export function StoreFormModal({ storeId = null, onClose }: {
  /** The store to edit; null adds a new one. */
  storeId?: number | null;
  onClose: () => void;
}) {
  const t = useT();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const isEdit = storeId !== null;
  const detail = useSuperadminStore(storeId);

  const [name,    setName]    = useState("");
  const [slug,    setSlug]    = useState("");
  const [email,   setEmail]   = useState("");
  const [phone,   setPhone]   = useState("");
  const [addr,    setAddr]    = useState<AddressParts>(EMPTY_ADDRESS);
  const [plan,    setPlan]    = useState("trial");
  const [bizType, setBizType] = useState("cstore");
  // A fraction (0.01 = 1%), like the Store column. Edit only: a new
  // store takes the model's default.
  const [federalTaxRate, setFederalTaxRate] = useState("0.01");

  // The store's first Admin, add only: the same five fields as every
  // new login (owner, 2026-12-06). Its errors come back as admin_*.
  const [admin, setAdmin] = useState<LoginFieldValues>(EMPTY_LOGIN);
  const [adminErrors, setAdminErrors] =
    useState<Partial<Record<LoginFieldKey, string>>>({});

  const [busy,        setBusy]        = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [loaded,      setLoaded]      = useState(false);

  // Fill the form once, when the store arrives.
  useEffect(() => {
    const s = detail.data?.store;
    if (!isEdit || !s || loaded) return;
    /* eslint-disable react-hooks/set-state-in-effect -- fill the edit form from the fetched store, once */
    setName(s.name);
    setSlug(s.slug);
    setEmail(s.email);
    setPhone(s.phone);
    setAddr(addressOf(s));
    setBizType(s.business_type || "msb_hybrid");
    setFederalTaxRate(String(s.federal_tax_rate ?? 0.01));
    setLoaded(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [detail.data, isEdit, loaded]);

  function clearFieldError(key: string) {
    setFieldErrors((e) => {
      if (!e[key]) return e;
      const next = { ...e };
      delete next[key];
      return next;
    });
  }

  function handleApiError(err: unknown) {
    const named = serverFieldErrors(err, ADMIN_FIELD);
    if (named) {
      const mine: Partial<Record<LoginFieldKey, string>> = {};
      const rest: Record<string, string> = {};
      for (const [k, v] of Object.entries(named)) {
        if ((LOGIN_KEYS as string[]).includes(k)) mine[k as LoginFieldKey] = v;
        else rest[k] = v;
      }
      setAdminErrors(mine);
      setFieldErrors(rest);
      setServerError(null);
      return;
    }
    if (!(err instanceof ApiError)) {
      setServerError(t("common.networkError"));
      return;
    }
    const d = (err.body as { detail?: unknown } | null)?.detail;
    if (d && typeof d === "object" && "field" in d && "message" in d) {
      const f = d as { field: string; message: string };
      setFieldErrors({ [f.field]: f.message });
      return;
    }
    if (Array.isArray(d) && d.length > 0) {
      const first = d[0] as { loc?: unknown[]; msg?: string };
      const loc = Array.isArray(first.loc) ? first.loc : [];
      const field = loc.length > 1 ? String(loc[loc.length - 1]) : "";
      if (field) {
        setFieldErrors({ [field]: first.msg || err.message });
        return;
      }
    }
    setServerError(err.message);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    // The shared validators answer at once; the server checks again.
    const clientErrors: Record<string, string> = {};
    const emailErr = firstError(zEmailOptional, email.trim());
    if (emailErr) clientErrors.store_email = emailErr;
    const phoneErr = firstError(zPhoneOptional, phone.trim());
    if (phoneErr) clientErrors.store_phone = phoneErr;
    for (const [k, v] of Object.entries(addressErrors(addr))) clientErrors[`store_${k}`] = v;
    const loginErrors = isEdit ? {} : loginFieldErrors(admin);
    if (Object.keys(clientErrors).length > 0 || Object.keys(loginErrors).length > 0) {
      setFieldErrors(clientErrors);
      setAdminErrors(loginErrors);
      setServerError(null);
      return;
    }
    setAdminErrors({});
    setBusy(true);
    setServerError(null);
    setFieldErrors({});
    try {
      if (isEdit) {
        // No plan: a store's plan changes on its Billing tab (Comp,
        // End comp, Extend trial), which keep Stripe and the comp
        // record straight (audit 2026-12-17 S1).
        const body: SuperadminStoreUpdateBody = {
          name: name.trim(), slug: slug.trim(), email: email.trim(),
          phone: phone.trim(), ...addressBody(addr),
          business_type: bizType,
        };
        const rate = Number.parseFloat(federalTaxRate);
        if (Number.isFinite(rate)) body.federal_tax_rate = rate;
        await updateSuperadminStore(storeId, body);
        // Every platform list shows the store (Stores, Users, the
        // dashboard, Billing) and its business type picks its modules
        // and what a role may hold: refresh all of it.
        void queryClient.invalidateQueries({ queryKey: ["superadmin"] });
        toast({ message: t("saForm.updated"), tone: "success" });
        onClose();
      } else {
        const body: SuperadminStoreCreateBody = {
          name: name.trim(), slug: slug.trim(), email: email.trim(),
          phone: phone.trim(), ...addressBody(addr), plan,
          business_type: bizType,
          admin_name: admin.full_name.trim(),
          admin_email: admin.email.trim(),
          admin_phone: admin.phone.trim(),
          ...Object.fromEntries(
            Object.entries(addressBody(admin)).map(([k, v]) => [`admin_${k}`, v]),
          ),
          admin_password: admin.password,
        };
        const saved = await createSuperadminStore(body);
        void queryClient.invalidateQueries({ queryKey: ["superadmin"] });
        toast({ message: t("saForm.created", { name: body.name }), tone: "success" });
        onClose();
        // Open the new store: setting it up is the next job.
        if (saved?.store?.store_id) navigate(`/superadmin/stores/${saved.store.store_id}/drill`);
      }
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusy(false);
    }
  }

  const title = isEdit ? t("saForm.editTitle") : t("saForm.addTitle");

  if (isEdit && !loaded) {
    return (
      <Modal open onClose={onClose} title={title} size="lg">
        {detail.isError ? (
          <ErrorState
            message={t("saForm.loadFailed", { reason: apiErrorMessage(detail.error, "") }).trimEnd()}
            onRetry={() => { void detail.refetch(); }}
          />
        ) : <Loading />}
      </Modal>
    );
  }

  return (
    <Modal open onClose={onClose} title={title} size="lg" disabled={busy}>
      <form className={styles.form} onSubmit={(e) => { void onSubmit(e); }} autoComplete="off" noValidate>
        {serverError && <Alert tone="error">{serverError}</Alert>}

        <div className={styles.sectionTitle}>{t("saForm.businessInfo")}</div>
        <div className={styles.formGrid}>
          <Field label={t("saForm.name")} error={fieldErrors.name} required>
            <Input
              type="text" required maxLength={120} value={name}
              onChange={(e) => { setName(e.target.value); clearFieldError("name"); }}
              placeholder={t("saForm.namePlaceholder")} disabled={busy}
            />
          </Field>
          <Field label={t("saForm.slug")} required error={fieldErrors.slug} hint={t("saForm.slugHint")}>
            <Input
              type="text" required maxLength={60} value={slug}
              onChange={(e) => { setSlug(e.target.value); clearFieldError("slug"); }}
              placeholder={t("saForm.slugPlaceholder")} disabled={busy}
            />
          </Field>
          <Field label={t("common.email")} error={fieldErrors.store_email}>
            <Input
              type="email" maxLength={120} value={email}
              onChange={(e) => { setEmail(e.target.value); clearFieldError("store_email"); }}
              placeholder="store@business.com" disabled={busy}
            />
          </Field>
          <Field label={t("common.phone")} error={fieldErrors.store_phone} hint={t("saForm.phoneHint")}>
            <PhoneField
              value={phone}
              onChange={(v) => { setPhone(v); clearFieldError("store_phone"); }}
              disabled={busy}
              aria-invalid={Boolean(fieldErrors.store_phone)}
            />
          </Field>
          <div style={WIDE}>
            <AddressFields
              value={addr}
              onChange={(next, key) => { setAddr(next); clearFieldError(`store_${key}`); }}
              errors={Object.fromEntries(
                ADDRESS_KEYS.map((k) => [k, fieldErrors[`store_${k}`]]),
              )}
              disabled={busy}
            />
          </div>
          <Field label={t("saForm.bizType")} error={fieldErrors.business_type}>
            <Select
              value={bizType}
              onChange={(e) => { setBizType(e.target.value); clearFieldError("business_type"); }}
              disabled={busy}
            >
              {BUSINESS_TYPE_OPTIONS.map((b) => (
                <option key={b.value} value={b.value}>{t(b.label)}</option>
              ))}
            </Select>
          </Field>
          {!isEdit && (
            <Field label={t("saStores.colPlan")} error={fieldErrors.plan}>
              <Select
                value={plan}
                onChange={(e) => { setPlan(e.target.value); clearFieldError("plan"); }}
                disabled={busy}
              >
                {PLAN_OPTIONS.map((p) => <option key={p} value={p}>{planLabel(p)}</option>)}
              </Select>
            </Field>
          )}
          {isEdit && (
            <Field label={t("saForm.taxRate")} error={fieldErrors.federal_tax_rate} hint={t("saForm.taxHint")}>
              <Input
                type="number" step="0.0001" min="0" max="1" value={federalTaxRate}
                onChange={(e) => { setFederalTaxRate(e.target.value); clearFieldError("federal_tax_rate"); }}
                disabled={busy}
              />
            </Field>
          )}
        </div>

        {!isEdit && (
          <>
            <div className={styles.sectionTitle}>{t("saForm.adminLogin")}</div>
            <LoginFields
              value={admin}
              onChange={(next, key) => {
                setAdmin(next);
                setAdminErrors((e) => {
                  if (!e[key]) return e;
                  const n = { ...e };
                  delete n[key];
                  return n;
                });
              }}
              errors={adminErrors}
              disabled={busy}
            />
          </>
        )}

        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button
            type="submit" busy={busy}
            disabled={busy || !name || !slug}
          >
            {busy
              ? (isEdit ? t("common.saving") : t("saForm.creating"))
              : (isEdit ? t("common.saveChanges") : t("saForm.create"))}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

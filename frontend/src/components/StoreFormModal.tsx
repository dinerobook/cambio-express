import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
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
import styles from "./StoreFormModal.module.css";

// The platform's Add store / Edit store popup (owner, 2026-12-03: a
// short form is a popup on the page that lists the thing, never a page
// of its own; UI-STANDARDS §2 "Popup or page"). Stores opens it to add,
// a store's page opens it to edit. Field errors mirror the endpoint's
// 409 `{detail: {field, message}}` and 422 array shapes.
//
// Mount it only while open: each open starts from a fresh form.

const PLAN_OPTIONS = ["trial", "basic", "pro", "inactive"];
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
  const [address, setAddress] = useState("");
  const [plan,    setPlan]    = useState("trial");
  const [bizType, setBizType] = useState("cstore");
  // A fraction (0.01 = 1%), like the Store column. Edit only: a new
  // store takes the model's default.
  const [federalTaxRate, setFederalTaxRate] = useState("0.01");

  // The first login, add only. The default name is written in the
  // reader's language: once saved it is the person's own name.
  const [adminName,     setAdminName]     = useState(() => t("saForm.defaultAdmin"));
  const [initialRole,   setInitialRole]   = useState("admin");
  const [adminUsername, setAdminUsername] = useState("admin");
  const [adminPassword, setAdminPassword] = useState("");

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
    setAddress(s.address);
    setPlan(s.plan || "trial");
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
    if (emailErr) clientErrors.email = emailErr;
    const phoneErr = firstError(zPhoneOptional, phone.trim());
    if (phoneErr) clientErrors.phone = phoneErr;
    if (Object.keys(clientErrors).length > 0) {
      setFieldErrors(clientErrors);
      setServerError(null);
      return;
    }
    setBusy(true);
    setServerError(null);
    setFieldErrors({});
    try {
      if (isEdit) {
        const body: SuperadminStoreUpdateBody = {
          name: name.trim(), slug: slug.trim(), email: email.trim(),
          phone: phone.trim(), address: address.trim(), plan,
          business_type: bizType,
        };
        const rate = Number.parseFloat(federalTaxRate);
        if (Number.isFinite(rate)) body.federal_tax_rate = rate;
        await updateSuperadminStore(storeId, body);
        void queryClient.invalidateQueries({ queryKey: ["superadmin", "store", storeId] });
        void queryClient.invalidateQueries({ queryKey: ["superadmin", "store-drill", storeId] });
        void queryClient.invalidateQueries({ queryKey: ["superadmin", "stores"] });
        toast({ message: t("saForm.updated"), tone: "success" });
        onClose();
      } else {
        const body: SuperadminStoreCreateBody = {
          name: name.trim(), slug: slug.trim(), email: email.trim(),
          phone: phone.trim(), address: address.trim(), plan,
          business_type: bizType,
          admin_username: adminUsername.trim() || "admin",
          admin_name: adminName.trim() || t("saForm.defaultAdmin"),
          admin_password: adminPassword,
          initial_role: initialRole,
        };
        const saved = await createSuperadminStore(body);
        void queryClient.invalidateQueries({ queryKey: ["superadmin", "stores"] });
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
      <form className={styles.form} onSubmit={(e) => { void onSubmit(e); }} autoComplete="off">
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
          <Field label={t("common.email")} error={fieldErrors.email}>
            <Input
              type="email" maxLength={120} value={email}
              onChange={(e) => { setEmail(e.target.value); clearFieldError("email"); }}
              placeholder="owner@business.com" disabled={busy}
            />
          </Field>
          <Field label={t("common.phone")} error={fieldErrors.phone} hint={t("saForm.phoneHint")}>
            <PhoneField
              value={phone}
              onChange={(v) => { setPhone(v); clearFieldError("phone"); }}
              disabled={busy}
              aria-invalid={Boolean(fieldErrors.phone)}
            />
          </Field>
          <Field label={t("store.address")} error={fieldErrors.address} style={WIDE}>
            <Input
              type="text" maxLength={255} value={address}
              onChange={(e) => { setAddress(e.target.value); clearFieldError("address"); }}
              placeholder={t("saForm.addressPlaceholder")} disabled={busy}
            />
          </Field>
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
          <Field label={t("saStores.colPlan")} error={fieldErrors.plan}>
            <Select
              value={plan}
              onChange={(e) => { setPlan(e.target.value); clearFieldError("plan"); }}
              disabled={busy}
            >
              {PLAN_OPTIONS.map((p) => <option key={p} value={p}>{planLabel(p)}</option>)}
            </Select>
          </Field>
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
            <div className={styles.formGrid}>
              <Field label={t("saForm.adminName")} error={fieldErrors.admin_name}>
                <Input
                  type="text" maxLength={120} value={adminName}
                  onChange={(e) => { setAdminName(e.target.value); clearFieldError("admin_name"); }}
                  placeholder={t("saForm.adminNamePlaceholder")} disabled={busy}
                />
              </Field>
              <Field label={t("saForm.adminUsername")} error={fieldErrors.admin_username} required>
                <Input
                  type="text" required maxLength={80} value={adminUsername}
                  onChange={(e) => { setAdminUsername(e.target.value); clearFieldError("admin_username"); }}
                  disabled={busy}
                />
              </Field>
              <Field
                label={t("saForm.initialRole")}
                hint={initialRole === "owner" ? t("saForm.ownerHint") : t("saForm.adminHint")}
              >
                <Select value={initialRole} onChange={(e) => setInitialRole(e.target.value)} disabled={busy}>
                  <option value="admin">{t("saForm.roleAdmin")}</option>
                  <option value="owner">{t("saForm.roleOwner")}</option>
                </Select>
              </Field>
              <Field label={t("saForm.password")} required error={fieldErrors.admin_password} style={WIDE}>
                <Input
                  type="password" required maxLength={200} value={adminPassword}
                  onChange={(e) => { setAdminPassword(e.target.value); clearFieldError("admin_password"); }}
                  placeholder={t("saForm.passwordPlaceholder")} autoComplete="new-password"
                  disabled={busy}
                />
              </Field>
            </div>
          </>
        )}

        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button
            type="submit" busy={busy}
            disabled={busy || !name || !slug || (!isEdit && !adminPassword)}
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

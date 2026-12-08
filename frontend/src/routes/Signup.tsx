import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { addressBody } from "../lib/address";

import { AuthChrome, StatusPill } from "../components/AuthChrome";
import { Alert, Button, Field, Input, Select } from "../components/ui";
import { previewReferral, signup, type ReferralPreview } from "../api/account";
import { LoginFields } from "../components/LoginFields";
import {
  EMPTY_LOGIN, loginFieldErrors, serverFieldErrors, type LoginFieldValues,
} from "../lib/loginFields";
import { apiErrorMessage } from "../lib/api";
import { persistLoginResponse } from "../lib/auth";
import styles from "./auth.module.css";
import { fmtMoney } from "../lib/formatters";
import { tNodes, useT } from "../i18n";

// Signup at /app/signup (U-4b). Creates a store + its first login,
// the store's Admin, + JWT in one POST; the token is already for the
// new store, so the dashboard opens straight away. Optional ?ref=
// preview reads /referral/<code> to show the inline "$X off" banner
// before the user submits.
export default function Signup() {
  const t = useT();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const refFromUrl = (params.get("ref") || "").toUpperCase();

  const [storeName, setStoreName] = useState("");
  // The store's first Admin: the same five fields as every new login
  // (owner, 2026-12-06). The email is the store's too.
  const [login,     setLogin]     = useState<LoginFieldValues>(EMPTY_LOGIN);
  const [refCode,   setRefCode]   = useState(refFromUrl);
  const [bizType,   setBizType]   = useState("cstore");
  const [busy,      setBusy]      = useState(false);
  const [error,     setError]     = useState<string | null>(null);
  const [errors,    setErrors]    = useState<Record<string, string>>({});
  const [referral,  setReferral]  = useState<ReferralPreview | null>(null);

  useEffect(() => {
    const code = refCode.trim().toUpperCase();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- debounced referral-code preview: clear local referral state when the input empties (the .then callback below sets it for non-empty codes)
    if (!code) { setReferral(null); return; }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      previewReferral(code).then(
        (r) => { if (!cancelled) setReferral(r); },
        () => { if (!cancelled) setReferral(null); },
      );
    }, 250);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [refCode]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const local: Record<string, string> = { ...loginFieldErrors(login) };
    if (!storeName.trim()) local.store_name = t("signup.storeNameNeeded");
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      const result = await signup({
        store_name: storeName.trim(),
        full_name:  login.full_name.trim(),
        email:      login.email.trim(),
        password:   login.password,
        phone:      login.phone.trim(),
        ...addressBody(login),
        ref_code:   refCode.trim().toUpperCase(),
        business_type: bizType,
      });
      persistLoginResponse(result);
      navigate("/home", { replace: true });
    } catch (err) {
      const fields = serverFieldErrors(err);
      if (fields) setErrors(fields);
      else setError(apiErrorMessage(err, t("signup.failed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthChrome navLink={{ to: "/login", label: t("signup.signInNav") }}>
      <StatusPill>{t("signup.trialPill")}</StatusPill>
      <div className={styles.cardTitle}>{t("signup.title")}</div>
      <div className={styles.cardSub}>{t("signup.subtitle")}</div>

      {referral && (
        <div className={styles.referralBanner}>
          {tNodes("signup.referral", {
            amount: <strong>{fmtMoney(referral.reward_referee_cents / 100)}</strong>,
          })}
        </div>
      )}

      <form onSubmit={onSubmit} noValidate style={{ display: "flex", flexDirection: "column", gap: "0.95rem" }}>
        {error && <Alert tone="error">{error}</Alert>}

        <Field label={t("signup.storeName")} required error={errors.store_name}>
          <Input
            type="text"
            value={storeName}
            onChange={(e) => setStoreName(e.target.value)}
            placeholder={t("signup.storeNamePlaceholder")}
            disabled={busy}
            required
          />
        </Field>
        <Field label={t("signup.businessType")}>
          <Select
            value={bizType}
            onChange={(e) => setBizType(e.target.value)}
            disabled={busy}
          >
            <option value="cstore">{t("signup.bizCstore")}</option>
            <option value="gas_station">{t("signup.bizGas")}</option>
            <option value="grocery">{t("signup.bizGrocery")}</option>
            <option value="msb_hybrid">{t("signup.bizMsb")}</option>
          </Select>
        </Field>
        <div className={styles.sectionLabel}>{t("signup.yourLogin")}</div>
        <LoginFields
          value={login}
          onChange={(next, key) => {
            setLogin(next);
            if (errors[key]) setErrors((prev) => { const n = { ...prev }; delete n[key]; return n; });
          }}
          errors={errors}
          disabled={busy}
        />
        <Field label={<>{tNodes("signup.referralLabel", { optional: <span className={styles.optional}>{t("signup.optional")}</span> })}</>}>
          <Input
            type="text"
            value={refCode}
            onChange={(e) => setRefCode(e.target.value.toUpperCase())}
            placeholder={t("signup.referralPlaceholder")}
            maxLength={12}
            disabled={busy}
            style={{
              textTransform: "uppercase",
              fontFamily: "var(--db-font-mono)",
              letterSpacing: "2px",
            }}
          />
        </Field>
        <Button
          type="submit"
          tone="primary"
          size="lg"
          busy={busy}
          disabled={busy}
          style={{ width: "100%" }}
        >
          {busy ? t("signup.creating") : t("signup.start")}
        </Button>
      </form>

      <div className={styles.loginPrompt}>
        {t("signup.haveAccount")} <Link to="/login">{t("signup.signIn")}</Link>
      </div>
    </AuthChrome>
  );
}

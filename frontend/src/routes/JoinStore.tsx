import { useEffect, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { AuthChrome, StatusPill } from "../components/AuthChrome";
import { LoginFields } from "../components/LoginFields";
import { Alert, Button, Field, Loading, PasswordInput, PasswordRules } from "../components/ui";
import {
  acceptInviteLink, joinWithInvite, lookUpInvite, type InviteLookup,
} from "../api/invites";
import { roleLabel } from "../api/roles";
import { switchStore } from "../api/switchStore";
import { STORE_HOME } from "../lib/home";
import { addressBody } from "../lib/address";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity, persistLoginResponse } from "../lib/auth";
import {
  EMPTY_LOGIN, loginFieldErrors, serverFieldErrors, type LoginFieldValues,
} from "../lib/loginFields";
import styles from "./auth.module.css";
import { useT, type MessageKey } from "../i18n";

// /app/join?token=… — the sign-up link in a store's invite email, for
// an email that has no DineroBook login (owner, 2026-12-04). The person
// types the five fields every new login has (the email is the
// invite's) and lands in the store with the invite's role, signed in.
// An email that has a login signs in (coming back here) and accepts:
// the link's token proves the mailbox, so this works even where the
// bell does not show the invite.

const ENDED: Record<Exclude<InviteLookup["status"], "pending">, MessageKey> = {
  expired: "join.expired",
  accepted: "join.used",
  declined: "join.declined",
  cancelled: "join.cancelled",
};

export default function JoinStore() {
  const t = useT();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [sp] = useSearchParams();
  const token = sp.get("token") ?? "";
  const [invite, setInvite] = useState<InviteLookup | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [login, setLogin] = useState<LoginFieldValues>(EMPTY_LOGIN);
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    lookUpInvite(token).then(
      (found) => {
        if (cancelled) return;
        setInvite(found);
        // The store's record for this person starts the form (one
        // person, one record: owner, 2026-12-09); they correct it.
        setLogin((l) => ({
          ...l, email: found.email,
          full_name: l.full_name || found.full_name,
          phone: l.phone || found.phone,
          address: l.address || found.address_line1,
          address_line2: l.address_line2 || found.address_line2,
          city: l.city || found.city,
          state: l.state || found.state,
          zip_code: l.zip_code || found.zip_code,
        }));
      },
      (err: unknown) => {
        if (!cancelled) setLookupError(apiErrorMessage(err, t("join.invalid")));
      },
    );
    return () => { cancelled = true; };
  }, [token, t]);

  async function acceptHere() {
    setBusy(true);
    setError(null);
    try {
      const done = await acceptInviteLink(token);
      await switchStore(done.store_id);
      qc.clear(); // every cached query belonged to the old store
      navigate(STORE_HOME, { replace: true });
    } catch (err) {
      setError(apiErrorMessage(err, t("join.acceptFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const local: Record<string, string> = {
      ...loginFieldErrors(login, { emailLocked: true }),
    };
    if (confirm !== login.password) local.confirm_password = t("reset.mismatch");
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      const result = await joinWithInvite({
        token,
        full_name: login.full_name.trim(),
        phone: login.phone.trim(),
        password: login.password,
        confirm_password: confirm,
        ...addressBody(login),
      });
      persistLoginResponse(result);
      navigate("/home", { replace: true });
    } catch (err) {
      const fields = serverFieldErrors(err);
      if (fields && !fields.email) setErrors(fields);
      else setError(apiErrorMessage(err, t("join.failed")));
    } finally {
      setBusy(false);
    }
  }

  const signedIn = getCurrentIdentity() != null;
  const back = <Link to="/login" className={styles.backLink}>{t("login.backToSignIn")}</Link>;
  const role = invite
    ? (invite.role === "admin" ? roleLabel("admin") : invite.role_name)
    : "";

  let body;
  if (!token || lookupError) {
    body = (
      <>
        <StatusPill tone="error">{t("join.invalidPill")}</StatusPill>
        <div className={styles.cardTitle}>{t("join.invalidTitle")}</div>
        <div className={styles.cardSub}>{lookupError ?? t("join.invalid")}</div>
        {back}
      </>
    );
  } else if (!invite) {
    body = <Loading />;
  } else if (invite.status !== "pending") {
    body = (
      <>
        <StatusPill tone="error">{t("join.invalidPill")}</StatusPill>
        <div className={styles.cardTitle}>{t("join.invalidTitle")}</div>
        <div className={styles.cardSub}>{t(ENDED[invite.status])}</div>
        {back}
      </>
    );
  } else if (invite.has_login && signedIn) {
    body = (
      <>
        <StatusPill>{t("join.pill")}</StatusPill>
        <div className={styles.cardTitle}>{t("join.title", { store: invite.store_name })}</div>
        <div className={styles.cardSub}>{t("join.acceptLead", { store: invite.store_name, role })}</div>
        {error && <Alert tone="error">{error}</Alert>}
        <Button
          tone="primary" size="lg" style={{ width: "100%" }} busy={busy} disabled={busy}
          onClick={() => { void acceptHere(); }}
        >
          {t("join.accept")}
        </Button>
      </>
    );
  } else if (invite.has_login) {
    body = (
      <>
        <StatusPill>{t("join.pill")}</StatusPill>
        <div className={styles.cardTitle}>{t("join.title", { store: invite.store_name })}</div>
        <div className={styles.cardSub}>{t("join.hasLogin", { email: invite.email })}</div>
        <Button
          tone="primary" size="lg" style={{ width: "100%" }}
          onClick={() => navigate("/login", { state: { from: `/join?token=${encodeURIComponent(token)}` } })}
        >
          {t("join.signInToAccept")}
        </Button>
      </>
    );
  } else {
    body = (
      <>
        <StatusPill>{t("join.pill")}</StatusPill>
        <div className={styles.cardTitle}>{t("join.title", { store: invite.store_name })}</div>
        <div className={styles.cardSub}>{t("join.subtitle", { store: invite.store_name, role })}</div>
        <form onSubmit={(e) => { void onSubmit(e); }} noValidate style={{ display: "flex", flexDirection: "column", gap: "0.95rem" }}>
          {error && <Alert tone="error">{error}</Alert>}
          <LoginFields
            value={login}
            onChange={(next, key) => {
              setLogin(next);
              if (errors[key]) setErrors((prev) => { const n = { ...prev }; delete n[key]; return n; });
            }}
            errors={errors}
            disabled={busy}
            emailLocked
            emailLockedHint={t("join.emailHint")}
          />
          <Field label={t("join.confirmPassword")} required error={errors.confirm_password}>
            <PasswordInput
              autoComplete="new-password" value={confirm}
              onChange={(e) => {
                setConfirm(e.target.value);
                if (errors.confirm_password) setErrors((prev) => { const n = { ...prev }; delete n.confirm_password; return n; });
              }}
              disabled={busy}
            />
          </Field>
          <PasswordRules value={login.password} confirm={confirm} />
          <Button type="submit" tone="primary" size="lg" busy={busy} disabled={busy} style={{ width: "100%" }}>
            {t("join.submit")}
          </Button>
        </form>
        {back}
      </>
    );
  }

  return (
    <AuthChrome navLink={{ to: "/login", label: t("login.backToSignIn") }}>
      {body}
    </AuthChrome>
  );
}

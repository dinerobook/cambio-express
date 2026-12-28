import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { AuthChrome } from "../components/AuthChrome";
import { LoginShowcase } from "../components/LoginShowcase";
import { Alert, Button, Checkbox, Field, Input, PasswordInput, Pill } from "../components/ui";
import { api, apiErrorMessage } from "../lib/api";
import { persistLoginResponse } from "../lib/auth";
import { afterMemberLogin } from "../api/switchStore";
import { CHECK_HOME } from "../components/navConfig";
import { useT } from "../i18n";
import { inDesktopApp } from "../lib/scanner";
import styles from "./Login.module.css";
import chrome from "./auth.module.css";
import {
  readStoreChoices, type StoreChoice,
} from "./loginStoreChoices";
import type { components } from "../api/openapi";

type LoginResponse = components["schemas"]["LoginResponse"];

interface LocationState {
  from?: string;
}

interface PendingState {
  pending_token: string;
  has_recovery_codes: boolean;
}


/** SPA sign-in, inside the one auth chrome every logged-out page
 *  uses (AuthChrome), with the product panel beside it. This is
 *  also what the site root shows a signed-out visitor (Home), with
 *  more under it (`below`). Two-step when the role requires 2FA (superadmin):
 *  step 1 POSTs creds, step 2 verifies a 6-digit TOTP or recovery
 *  code. Admin/employee skip step 2 and get the token straight
 *  from /login-cross-store.
 *
 *  Inside the Check Desk Windows app it is check cashing's own sign-in
 *  (AuthChrome draws that one), and it tells the server so: someone
 *  without check cashing is refused with the reason (Auth INVARIANTS
 *  "Signing in to Check Desk"). */
export default function Login({ below }: { below?: ReactNode }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError]       = useState<string | null>(null);
  const [busy, setBusy]         = useState(false);
  const [pending, setPending]   = useState<PendingState | null>(null);
  const [storeChoices, setStoreChoices] =
    useState<StoreChoice[] | null>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const t = useT();
  // Where to go after signing in: the page a guard sent the person
  // from, else the page an ended session was on (`?next=`, set by
  // `api()` when it sends a dead session here; only an in-app path).
  const params = new URLSearchParams(location.search);
  const stateDest = (location.state as LocationState | null)?.from
    ?? inAppPath(params.get("next"));
  const sessionEnded = params.get("expired") === "1";
  const desk = inDesktopApp();
  const home = desk ? CHECK_HOME : "/dashboard";
  const forApp = desk ? { app: "check_desk" as const } : {};

  async function finishLogin(result: LoginResponse) {
    persistLoginResponse({
      user_id:     result.user_id,
      username:    result.username ?? "",
      full_name:   result.full_name ?? "",
      role:        result.role ?? "",
      store_id:    result.store_id ?? null,
      permissions: result.permissions ?? [],
      refresh_jti: result.refresh_jti ?? undefined,
    });
    // Someone who works at more than one store picks one (or goes
    // back to the store this device remembers).
    if (await afterMemberLogin() === "pick") {
      navigate(home, { replace: true, state: { pickStore: true } });
      return;
    }
    navigate(stateDest || home, { replace: true });
  }

  async function handleResult(result: LoginResponse) {
    if (result.requires_totp && result.pending_token) {
      if (result.enroll_required) {
        navigate("/login/2fa/enroll", {
          state: { pending_token: result.pending_token },
          replace: true,
        });
        return;
      }
      setPending({
        pending_token: result.pending_token,
        has_recovery_codes: result.has_recovery_codes ?? false,
      });
      return;
    }
    await finishLogin(result);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const result = await api<LoginResponse>("/api/v2/auth/login-cross-store", {
        method: "POST",
        json: { username: username.trim(), password, ...forApp },
      });
      await handleResult(result);
    } catch (err) {
      // Credentials good at more than one store — ask which, rather
      // than guessing or refusing. Usernames are unique per store,
      // so the same person can legitimately exist at several.
      const choices = readStoreChoices(err);
      if (choices) {
        setStoreChoices(choices);
      } else {
        setError(apiErrorMessage(err, t("common.networkError")));
      }
    } finally {
      setBusy(false);
    }
  }

  /** Re-submit with the store the user picked. */
  async function onPickStore(storeId: number) {
    setError(null);
    setBusy(true);
    try {
      const result = await api<LoginResponse>("/api/v2/auth/login", {
        method: "POST",
        json: {
          username: username.trim(), password, store_id: storeId, ...forApp,
        },
      });
      await handleResult(result);
    } catch (err) {
      setError(apiErrorMessage(err, t("common.networkError")));
      setStoreChoices(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthChrome
      navLink={desk ? null : { to: "/signup", label: t("login.createAccountNav") }}
      aside={<LoginShowcase />}
      below={below}
    >
      <div className={chrome.stack}>
      {pending ? (
        <SecondFactor
          state={pending}
          onSuccess={finishLogin}
          onCancel={() => { setPending(null); setError(null); }}
        />
      ) : storeChoices ? (
        <StorePicker
          choices={storeChoices}
          busy={busy}
          error={error}
          onPick={(id) => { void onPickStore(id); }}
          onCancel={() => { setStoreChoices(null); setError(null); }}
        />
      ) : (
        <PrimaryForm
          username={username} setUsername={setUsername}
          password={password} setPassword={setPassword}
          error={error}
          notice={sessionEnded && !error ? t("login.sessionEnded") : null}
          busy={busy}
          desk={desk}
          onSubmit={onSubmit}
        />
      )}
      </div>
    </AuthChrome>
  );
}


/** `next` when it is a path inside the app ("/transfers?page=2");
 *  anything else (another site, "//host", a sign-in page) is ignored. */
function inAppPath(next: string | null): string | undefined {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("\\")) {
    return undefined;
  }
  return next.startsWith("/login") ? undefined : next;
}

function PrimaryForm({
  username, setUsername, password, setPassword, error, notice, busy, desk, onSubmit,
}: {
  username: string;
  setUsername: (v: string) => void;
  password: string;
  setPassword: (v: string) => void;
  error: string | null;
  /** Why the person is here ("your session has ended"). */
  notice: string | null;
  busy: boolean;
  /** The Check Desk Windows app. */
  desk: boolean;
  onSubmit: (e: FormEvent) => void;
}) {
  const t = useT();
  return (
    <>
      <h2 className={chrome.cardTitle} style={{ margin: 0 }}>{t(desk ? "desk.signIn" : "login.title")}</h2>
      <p className={chrome.cardSub} style={{ margin: 0 }}>{t(desk ? "desk.signInSub" : "login.subtitle")}</p>

      {notice && <Alert tone="info">{notice}</Alert>}
      {error && <Alert tone="error">{error}</Alert>}

      <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
        <Field label={t("login.username")}>
          <Input
            type="text"
            placeholder={t("login.usernamePlaceholder")}
            autoFocus required
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            disabled={busy}
          />
        </Field>
        <Field
          label={
            <span style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span>{t("login.password")}</span>
              <Link
                to="/forgot-password"
                style={{ fontSize: "0.78rem", color: "var(--db-neon)", fontWeight: 500, textDecoration: "none" }}
              >
                {t("login.forgot")}
              </Link>
            </span>
          }
        >
          <PasswordInput
            placeholder="••••••••"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            disabled={busy}
          />
        </Field>
        <Button
          type="submit"
          tone="primary"
          size="lg"
          busy={busy}
          disabled={busy || !username || !password}
          style={{ width: "100%" }}
        >
          {busy ? t("login.submitting") : t("login.submit")}
        </Button>
      </form>

      {/* The "Employee? Enter your store code" box that used to sit
          here is gone. Everyone — admin, employee — signs in
          with the form above; sending cashiers off to a slug-scoped
          page was the last thing making a simple sign-in feel
          complicated. An old /login/:slug link now lands here too. */}

      {desk ? (
        <div className={chrome.centerRow}>{t("desk.backOfficeNote")}</div>
      ) : (
        <>
          <div className={chrome.centerRow}>
            {t("login.newHere")} <Link to="/signup">{t("login.createAccount")}</Link>
          </div>

          {/* No uptime or encryption badges here: a claim on a sign-in
              page is either backed by a status page or it is decoration
              pretending to be one. */}
          <div className={chrome.footer}>
            <div className={chrome.copyright}>
              {t("login.copyright")} · <a href="/privacy">{t("common.privacy")}</a>
            </div>
          </div>
        </>
      )}
    </>
  );
}


/** More stores than this and the list gets a search box. */
const FEW_STORES = 5;

/** "Which store?" step. Only reachable once the password has
 *  already been verified, so listing the stores here reveals
 *  nothing the person doesn't already have access to. */
function StorePicker({
  choices, busy, error, onPick, onCancel,
}: {
  choices: StoreChoice[];
  busy: boolean;
  error: string | null;
  onPick: (storeId: number) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const [q, setQ] = useState("");
  const nameOf = (c: StoreChoice) =>
    c.store_name || t("login.storeNumber", { id: c.store_id });
  const needle = q.trim().toLowerCase();
  const shown = choices.filter((c) => nameOf(c).toLowerCase().includes(needle));
  return (
    <>
      <h2 className={chrome.cardTitle} style={{ margin: 0 }}>{t("login.pickStoreTitle")}</h2>
      <p className={chrome.cardSub} style={{ margin: 0 }}>
        {t("login.pickStoreSubtitle")}
      </p>

      {error && <Alert tone="error">{error}</Alert>}

      {/* A few are found at a glance (owner, 2026-12-27). */}
      {choices.length > FEW_STORES && (
        <Input
          type="search" autoFocus
          aria-label={t("login.searchStores")}
          placeholder={t("login.searchStores")}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      )}

      <div className={styles.storeChoices}>
        {shown.length === 0 && (
          <p className={chrome.cardSub} role="status" style={{ margin: 0 }}>
            {t("switchStore.noMatch")}. {t("switchStore.tryAnother")}
          </p>
        )}
        {shown.map((c) => (
          <button
            key={c.store_id}
            type="button"
            className={styles.storeChoice}
            onClick={() => onPick(c.store_id)}
            disabled={busy}
          >
            <span className={styles.storeChoiceName}>{nameOf(c)}</span>
            {c.role && (
              <span className={styles.storeChoiceRole}>{c.role}</span>
            )}
          </button>
        ))}
      </div>

      <Button
        type="button" tone="secondary" size="lg"
        onClick={onCancel} disabled={busy}
        style={{ width: "100%" }}
      >
        {t("common.back")}
      </Button>
    </>
  );
}


function SecondFactor({
  state, onSuccess, onCancel,
}: {
  state: PendingState;
  onSuccess: (result: LoginResponse) => void | Promise<void>;
  onCancel: () => void;
}) {
  const t = useT();
  const [mode, setMode]   = useState<"totp" | "recovery">("totp");
  const [code, setCode]   = useState("");
  const [remember, setRemember] = useState(false);
  const [busy, setBusy]   = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null); setBusy(true);
    const url =
      mode === "totp"
        ? "/api/v2/auth/login/totp"
        : "/api/v2/auth/login/recovery";
    try {
      const result = await api<LoginResponse>(url, {
        method: "POST",
        json: {
          pending_token: state.pending_token,
          code: code.trim(),
          remember_browser: remember,
        },
      });
      if (result.access_token) {
        await onSuccess(result);
      } else {
        setError(t("common.unexpectedResponse"));
      }
    } catch (err) {
      setError(apiErrorMessage(err, t("common.networkError")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Pill tone="accent" dot mono>{t("login.twoFactorPill")}</Pill>
      <h2 className={chrome.cardTitle} style={{ margin: 0 }}>{t("login.twoFactorTitle")}</h2>
      <p className={chrome.cardSub} style={{ margin: 0 }}>
        {mode === "totp"
          ? t("login.twoFactorTotpHint")
          : t("login.twoFactorRecoveryHint")}
      </p>

      {error && <Alert tone="error">{error}</Alert>}

      <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
        <Field label={mode === "totp" ? t("login.verificationCode") : t("login.recoveryCode")}>
          <Input
            type="text"
            autoComplete="one-time-code"
            autoFocus required
            value={code}
            onChange={(e) => setCode(e.target.value)}
            disabled={busy}
            inputMode={mode === "totp" ? "numeric" : "text"}
            pattern={mode === "totp" ? "[0-9]*" : undefined}
            placeholder={mode === "totp" ? "123456" : "ABCD-1234"}
            style={{
              fontFamily: "var(--db-font-mono)",
              fontSize: "1.15rem",
              letterSpacing: "0.1em",
            }}
          />
        </Field>
        <Checkbox checked={remember} onChange={setRemember} disabled={busy}>
          {t("login.rememberBrowser")}
        </Checkbox>
        <Button
          type="submit"
          tone="primary"
          size="lg"
          busy={busy}
          disabled={busy || !code}
          style={{ width: "100%" }}
        >
          {busy ? t("login.verifying") : t("login.verify")}
        </Button>
      </form>

      <div className={chrome.formActions}>
        {mode === "totp" && state.has_recovery_codes && (
          <Button
            tone="ghost"
            onClick={() => { setMode("recovery"); setCode(""); setError(null); }}
          >
            {t("login.useRecoveryCode")}
          </Button>
        )}
        {mode === "recovery" && (
          <Button
            tone="ghost"
            onClick={() => { setMode("totp"); setCode(""); setError(null); }}
          >
            {t("login.backToAuthenticator")}
          </Button>
        )}
        <Button tone="ghost" onClick={onCancel}>{t("common.cancel")}</Button>
      </div>

      <div className={chrome.footer}>
        <div className={chrome.copyright}>
          {t("login.copyright")} · <a href="/privacy">{t("common.privacy")}</a>
        </div>
      </div>
    </>
  );
}


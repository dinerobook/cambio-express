import { useEffect, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  subscribePush,
  unsubscribePush,
  updateNotifications,
  useNotifications,
  usePushStatus,
  type NotificationsUpdateBody,
} from "../api/account";
import { apiErrorMessage } from "../lib/api";
import {
  getPushPermission,
  hasLocalSubscription,
  pushSupported,
  subscribeBrowser,
  unsubscribeBrowser,
} from "../lib/push";
import {
  Alert, Button, Card, ErrorState, FormActions, Loading, PageHeader,
  PageShell, PageSkeleton, Section, SectionTitle, Switch, useToast,
} from "../components/ui";
import { useDirtyBaseline, useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./AccountNotifications.module.css";
import { BRAND_NAME } from "../lib/brand";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { tn, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

// /app/account/notifications — per-user email and push switches.
//
// Redesigned after the PaceUI study (owner, 2026-12-09): one card of
// switch rows grouped into "Your account" and "Your store", each row
// a title, one short line and its Email / Push switches. An alert
// that cannot reach this person (no trial, a role without the
// digest) is not shown. The browser's own push and the two messages
// that are always sent sit beside it.

export default function AccountNotifications() {
  const queryClient = useQueryClient();
  const { data, isLoading, isError, error, refetch } = useNotifications();

  const [draft, setDraft] = useState<NotificationsUpdateBody>({});
  const [busy, setBusy]   = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const toast = useToast();
  const t = useT();

  useEffect(() => {
    if (!data) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate local editable draft from server-fetched notifications once GET resolves
    setDraft({
      notify_trial_reminders:        data.notify_trial_reminders,
      notify_announcement_email:     data.notify_announcement_email,
      notify_locked_day_digest:      data.notify_locked_day_digest,
      notify_daily_summary:          data.notify_daily_summary,
      notify_trial_reminders_push:   data.notify_trial_reminders_push,
      notify_announcement_push:      data.notify_announcement_push,
      notify_locked_day_digest_push: data.notify_locked_day_digest_push,
      notify_daily_summary_push:     data.notify_daily_summary_push,
      notify_high_variance:          data.notify_high_variance,
      notify_high_variance_push:     data.notify_high_variance_push,
      notify_store_offline:          data.notify_store_offline,
      notify_store_offline_push:     data.notify_store_offline_push,
      notify_ticket_updates:         data.notify_ticket_updates,
      notify_ticket_updates_push:    data.notify_ticket_updates_push,
      notify_new_sign_in:            data.notify_new_sign_in,
      notify_new_sign_in_push:       data.notify_new_sign_in_push,
    });
  }, [data]);

  // The draft is empty until the GET hydrates it; that is the baseline.
  const { dirty, markSaved } = useDirtyBaseline(
    draft, Object.keys(draft).length > 0,
  );
  const guard = useUnsavedGuard(dirty && !busy, {
    message: t("notify.unsavedMessage"),
  });

  function set<K extends keyof NotificationsUpdateBody>(
    key: K, value: NotificationsUpdateBody[K],
  ) {
    setDraft((d) => ({ ...d, [key]: value }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!data) return;
    setBusy(true);
    setServerError(null);
    try {
      await updateNotifications(draft);
      markSaved();
      toast({ message: t("notify.saved"), tone: "success" });
      queryClient.invalidateQueries({ queryKey: ["account", "notifications"] });
    } catch (err) {
      setServerError(
        apiErrorMessage(err, t("notify.networkError")),
      );
    } finally {
      setBusy(false);
    }
  }

  if (isLoading) {
    return (
      <PageShell>
        <PageHeader title={navWord("Notifications")} />
        <PageSkeleton header={false} />
      </PageShell>
    );
  }
  if (isError || !data) {
    return (
      <PageShell>
        <PageHeader title={navWord("Notifications")} />
        <ErrorState
          message={`${t("notify.loadFailed")} ${apiErrorMessage(error, "")}`.trimEnd()}
          onRetry={() => { void refetch(); }}
        />
      </PageShell>
    );
  }

  // A row shows only when the alert can reach this person (UI-STANDARDS
  // §1: a field that does not apply disappears). Grouped the way a
  // person thinks of them: about me, about my store.
  type Pair = [keyof NotificationsUpdateBody, keyof NotificationsUpdateBody];
  const row = (title: MessageKey, body: MessageKey, [email, push]: Pair) => (
    <PrefRow
      key={email}
      title={t(title)}
      body={t(body)}
      disabled={busy}
      email={draft[email] ?? false}
      onEmail={(v) => set(email, v)}
      push={draft[push] ?? false}
      onPush={(v) => set(push, v)}
    />
  );
  const accountRows = [
    row("notify.signInTitle", "notify.signInBody", ["notify_new_sign_in", "notify_new_sign_in_push"]),
    row("notify.ticketTitle", "notify.ticketBody", ["notify_ticket_updates", "notify_ticket_updates_push"]),
    row("notify.announceTitle", "notify.announceBody", ["notify_announcement_email", "notify_announcement_push"]),
  ];
  const storeRows = [
    data.locked_day_digest_applies && row("notify.digestTitle", "notify.digestBody", ["notify_locked_day_digest", "notify_locked_day_digest_push"]),
    data.daily_summary_applies && row("notify.summaryTitle", "notify.summaryBody", ["notify_daily_summary", "notify_daily_summary_push"]),
    data.high_variance_applies && row("notify.varianceTitle", "notify.varianceBody", ["notify_high_variance", "notify_high_variance_push"]),
    data.store_offline_applies && row("notify.offlineTitle", "notify.offlineBody", ["notify_store_offline", "notify_store_offline_push"]),
    data.trial_toggle_applies && row("notify.trialTitle", "notify.trialBody", ["notify_trial_reminders", "notify_trial_reminders_push"]),
  ].filter(Boolean);

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader title={navWord("Notifications")} subtitle={t("notify.subtitle")} />

      <div className={styles.layout}>
        <Card>
          <form onSubmit={onSubmit} autoComplete="off" className={styles.form}>
            <div className={styles.cardHead}>
              <SectionTitle>{t("notify.alertsTitle")}</SectionTitle>
              <p className={styles.cardSub}>{t("notify.alertsSub")}</p>
            </div>
            {serverError && <Alert tone="error">{serverError}</Alert>}

            <PrefGroup title={t("notify.groupAccount")}>{accountRows}</PrefGroup>
            {storeRows.length > 0 && (
              <PrefGroup title={t("notify.groupStore")}>{storeRows}</PrefGroup>
            )}

            <FormActions guard={guard}>
              <Button type="submit" busy={busy} disabled={busy}>
                {busy ? t("common.saving") : t("notify.save")}
              </Button>
            </FormActions>
          </form>
        </Card>

        <div className={styles.side}>
          <Section title={t("notify.browserTitle")}>
            <BrowserPushCard />
          </Section>
          <Section title={t("notify.alwaysTitle")}>
            <Card>
              <ul className={styles.always}>
                <li>{t("notify.alwaysReset")}</li>
                <li>{t("notify.alwaysBanner", { brand: BRAND_NAME })}</li>
              </ul>
            </Card>
          </Section>
        </div>
      </div>
    </PageShell>
  );
}


/** A titled block of alert rows ("Your account", "Your store"). */
function PrefGroup({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className={styles.group} aria-label={title}>
      <h3 className={styles.groupTitle}>{title}</h3>
      <div className={styles.rows}>{children}</div>
    </section>
  );
}


/** One alert: what it is on the left, its Email and Push switches on
 *  the right (under it on a phone). */
function PrefRow({
  title, body, disabled, email, onEmail, push, onPush,
}: {
  title:    string;
  body:     string;
  disabled: boolean;
  email:    boolean;
  onEmail:  (v: boolean) => void;
  push:     boolean;
  onPush:   (v: boolean) => void;
}) {
  const t = useT();
  return (
    <div className={styles.row}>
      <div className={styles.rowText}>
        <div className={styles.rowTitle}>{title}</div>
        <div className={styles.rowBody}>{body}</div>
      </div>
      <div className={styles.rowSwitches}>
        <Switch
          checked={email}
          disabled={disabled}
          onChange={onEmail}
          aria-label={t("notify.emailAria", { title })}
        >
          <span className={styles.switchLabel}>{t("notify.email")}</span>
        </Switch>
        <Switch
          checked={push}
          disabled={disabled}
          onChange={onPush}
          aria-label={t("notify.pushAria", { title })}
        >
          <span className={styles.switchLabel}>{t("notify.push")}</span>
        </Switch>
      </div>
    </div>
  );
}


function BrowserPushCard() {
  const queryClient = useQueryClient();
  const { data: status, isLoading } = usePushStatus();
  const [localSubscribed, setLocalSubscribed] = useState<boolean>(false);
  const [permission, setPermission] = useState(getPushPermission());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();
  const t = useT();
  const supported = pushSupported();

  // Sync local "is this browser subscribed?" once on mount + after
  // every action.  The server cross-device count comes from
  // ``usePushStatus``; this hook is purely about THIS browser.
  useEffect(() => {
    void (async () => {
      const has = await hasLocalSubscription();
      setLocalSubscribed(has);
    })();
  }, []);

  if (!supported) {
    return (
      <Card>
        <p className={styles.pushUnsupported}>
          {t("notify.pushUnsupported")}
        </p>
      </Card>
    );
  }

  if (isLoading) {
    return <Card><Loading /></Card>;
  }

  if (!status?.enabled) {
    return (
      <Card>
        <p className={styles.pushUnsupported}>
          {t("notify.pushNotConfigured")}
        </p>
      </Card>
    );
  }

  async function onEnable() {
    if (!status?.public_key) return;
    setBusy(true); setError(null);
    try {
      const env = await subscribeBrowser(status.public_key);
      await subscribePush({
        endpoint:   env.endpoint,
        p256dh:     env.p256dh,
        auth:       env.auth,
        user_agent: env.userAgent,
      });
      setLocalSubscribed(true);
      setPermission(getPushPermission());
      toast({
        message: t("notify.enabledToast"),
        tone: "success",
      });
      queryClient.invalidateQueries({ queryKey: ["account", "push-status"] });
    } catch (err) {
      setError(
        apiErrorMessage(err, t("notify.enableFailed"), { anyError: true }),
      );
    } finally {
      setBusy(false);
    }
  }

  async function onDisable() {
    setBusy(true); setError(null);
    try {
      const endpoint = await unsubscribeBrowser();
      if (endpoint) {
        await unsubscribePush({ endpoint });
      }
      setLocalSubscribed(false);
      toast({
        message: t("notify.disabledToast"),
        tone: "success",
      });
      queryClient.invalidateQueries({ queryKey: ["account", "push-status"] });
    } catch (err) {
      setError(
        apiErrorMessage(err, t("notify.disableFailed"), { anyError: true }),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <div className={styles.pushRow}>
        <div className={styles.pushStatus}>
          <span
            className={`${styles.pushDot} ${localSubscribed ? styles.pushDotOn : styles.pushDotOff}`}
            aria-hidden="true"
          />
          {localSubscribed
            ? t("notify.onHere")
            : t("notify.offHere")}
          {status.device_count > 0 && (
            <span className={styles.pushDeviceHint}>
              {" "}{tn("notify.devices", status.device_count, fmtNumber)}
            </span>
          )}
        </div>

        {error && <Alert tone="error">{error}</Alert>}
        {permission === "denied" && (
          <Alert tone="info">
            {t("notify.blocked")}
          </Alert>
        )}

        <div className={styles.pushActions}>
          {!localSubscribed && (
            <Button
              type="button"
              busy={busy}
              disabled={busy || permission === "denied"}
              onClick={() => { void onEnable(); }}
            >
              {busy ? t("notify.enabling") : t("notify.enable")}
            </Button>
          )}
          {localSubscribed && (
            <Button
              type="button" tone="secondary"
              busy={busy} disabled={busy}
              onClick={() => { void onDisable(); }}
            >
              {busy ? t("notify.disabling") : t("notify.disable")}
            </Button>
          )}
        </div>

        <p className={styles.pushDeviceHint}>
          {t("notify.pushHint")}
        </p>
      </div>
    </Card>
  );
}

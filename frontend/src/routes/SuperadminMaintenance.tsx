import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import {
  Alert, Button, Card, ConfirmDialog, ErrorState, Field, FormActions, Input,
  Loading, PageHeader, PageShell, SectionTitle, useToast,
} from "../components/ui";
import { MaintenanceBannerBox } from "../components/MaintenanceBanner";
import { MAINTENANCE_STATUS_KEY, type MaintenanceState } from "../api/maintenance";
import { useDirtyBaseline, useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./SuperadminMaintenance.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// System → Maintenance. The switch shows a banner to every signed-in
// person (AppShell's MaintenanceBanner); it blocks nothing, and the
// page says so. One control: "Turn the banner on / off" saves at
// once, after a confirm that shows the banner as people will see it.
// While it is on, a changed message has its own "Save message".

const STATE_KEY = ["superadmin", "maintenance"] as const;

function useMaintenanceState() {
  return useQuery<MaintenanceState>({
    enabled: canDo("sa_maintenance.read"),
    queryKey: STATE_KEY,
    queryFn: () => api<MaintenanceState>("/api/v2/superadmin/maintenance"),
  });
}

export default function SuperadminMaintenance() {
  const t = useT();
  const { data, isLoading, isError, error: loadError, refetch } = useMaintenanceState();
  const qc = useQueryClient();
  const toast = useToast();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [hydrated, setHydrated] = useState(false);
  // Without the save right the card only shows the state.
  const canSave = canDo("sa_maintenance.update");
  const enabled = data?.enabled ?? false;

  useEffect(() => {
    if (data) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate the message from the server-fetched maintenance config
      setMessage(data.message);
      setHydrated(true);
    }
  }, [data]);

  const { dirty, markSaved } = useDirtyBaseline({ message }, hydrated);
  const guard = useUnsavedGuard(dirty && !busy, {
    message: t("saMaint.unsaved"),
  });

  /** Save the switch and the message together; true when it landed. */
  async function save(next: boolean, inDialog: boolean): Promise<boolean> {
    if (saving.current) return false;
    saving.current = true;
    setBusy(true);
    setError(null);
    setConfirmError(null);
    try {
      const saved = await api<MaintenanceState>("/api/v2/superadmin/maintenance", {
        method: "POST",
        json: { enabled: next, message: message.trim() },
      });
      markSaved();
      qc.setQueryData(STATE_KEY, saved);
      void qc.invalidateQueries({ queryKey: STATE_KEY });
      // The banner over this very page follows at once.
      void qc.invalidateQueries({ queryKey: MAINTENANCE_STATUS_KEY });
      return true;
    } catch (err) {
      const msg = apiErrorMessage(err, t("saMaint.saveFailed"));
      if (inDialog) setConfirmError(msg);
      else setError(msg);
      return false;
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  async function confirmSwitch() {
    const next = !enabled;
    if (await save(next, true)) {
      setConfirming(false);
      toast({
        message: next ? t("saMaint.onToast") : t("saMaint.offToast"),
        tone: next ? "warning" : "success",
      });
    }
  }

  async function saveMessage() {
    if (await save(enabled, false)) {
      toast({ message: t("saMaint.messageSaved"), tone: "success" });
    }
  }

  return (
    <PageShell maxWidth="48rem" gap="1.25rem">
      <PageCrumbs />

      <PageHeader
        title={navWord("Maintenance")}
        tip={t("saMaint.subtitle")}
      />

      {isLoading && <Loading />}

      {isError && (
        // No form without the real state: saving defaults would
        // switch a live maintenance window off and wipe its message.
        <ErrorState
          message={apiErrorMessage(loadError, t("saMaint.loadFailed"))}
          onRetry={() => { void refetch(); }}
        />
      )}

      {data && (
        <Card>
          <div className={styles.toggleCard}>
            <SectionTitle>{t("saMaint.status")}</SectionTitle>

            <div className={styles.statusRow}>
              <div>
                <span className={enabled ? styles.dotOn : styles.dotOff} />
                <span className={styles.statusLabel}>
                  {enabled ? t("saMaint.isOn") : t("saMaint.isOff")}
                </span>
              </div>
            </div>

            <Field
              label={t("saMaint.message")}
              hint={t("saMaint.messageHint")}
              tip={t("saMaint.messageTip")}
            >
              <Input
                type="text"
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                placeholder={t("saMaint.placeholder")}
                maxLength={500}
                readOnly={!canSave}
                className={styles.messageInput}
              />
            </Field>

            <Field label={t("saMaint.preview")}>
              <MaintenanceBannerBox message={message} preview />
            </Field>

            {error && <Alert tone="error">{error}</Alert>}

            {canSave && (
              <FormActions guard={guard}>
                {enabled && dirty && (
                  <Button
                    tone="secondary" busy={busy} disabled={busy}
                    onClick={() => { void saveMessage(); }}
                  >
                    {t("saMaint.saveMessage")}
                  </Button>
                )}
                <Button
                  tone={enabled ? "secondary" : "primary"}
                  disabled={busy}
                  onClick={() => { setConfirmError(null); setConfirming(true); }}
                >
                  {enabled ? t("saMaint.turnOff") : t("saMaint.turnOn")}
                </Button>
              </FormActions>
            )}
          </div>
        </Card>
      )}

      <ConfirmDialog
        open={confirming}
        title={enabled ? t("saMaint.confirmOffTitle") : t("saMaint.confirmOnTitle")}
        message={enabled ? t("saMaint.confirmOffBody") : (
          <div className={styles.confirmBody}>
            <p className={styles.confirmText}>{t("saMaint.confirmOnBody")}</p>
            <MaintenanceBannerBox message={message} preview />
          </div>
        )}
        confirmLabel={enabled ? t("saMaint.turnOff") : t("saMaint.turnOn")}
        busy={busy}
        error={confirmError}
        onConfirm={() => { void confirmSwitch(); }}
        onCancel={() => setConfirming(false)}
      />
    </PageShell>
  );
}

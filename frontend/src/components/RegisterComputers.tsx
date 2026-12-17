import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  createAgentPairing, revokeAgentKey, useAgentKeys,
  type AgentKeyRow, type AgentPairing,
} from "../api/posimport";
import {
  Barcode, Button, Card, ConfirmDialog, DataTable, Pill, Section,
  type DataColumn, useToast,
} from "./ui";
import { formatDate, formatDateTime, formatTime } from "../lib/datetime";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useT } from "../i18n";
import styles from "./RegisterComputers.module.css";

/**
 * Account → Devices → Register computers: the store computers that
 * send the register's files (DineroBook Manager). "Connect a computer"
 * makes a one-time code (10 minutes) the person types or scans there;
 * each connected computer is listed with its last upload and can be
 * revoked. Moved here from the Register import page when that page
 * went (owner, 2026-12-16). Written for people who are not at ease
 * with computers: big buttons that say what they do, one line of help.
 * The page shows it only to someone with `register_connection.update`
 * while a store is picked; the server checks the same box.
 */
export function RegisterComputers() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const keys = useAgentKeys();
  // The connect code on screen (10 minutes, one use).
  const [pairing, setPairing] = useState<AgentPairing | null>(null);
  const [pairBusy, setPairBusy] = useState(false);
  // The computer a revoke waits on: it stops uploading at once, so it
  // is never one click.
  const [revoking, setRevoking] = useState<AgentKeyRow | null>(null);
  const [revokeBusy, setRevokeBusy] = useState(false);

  async function onConnect() {
    setPairBusy(true);
    try {
      setPairing(await createAgentPairing());
    } catch (err) {
      toastApiError(err, t("regPc.connectFailed"));
    } finally {
      setPairBusy(false);
    }
  }

  async function onRevoke() {
    if (!revoking) return;
    setRevokeBusy(true);
    try {
      await revokeAgentKey(revoking.id);
      toast({ message: t("regPc.revokedToast"), tone: "success" });
      void qc.invalidateQueries({ queryKey: ["posimport", "agent-keys"] });
      setRevoking(null);
    } catch (err) {
      toastApiError(err, t("regPc.revokeFailed"));
    } finally {
      setRevokeBusy(false);
    }
  }

  const columns: DataColumn<AgentKeyRow>[] = [
    {
      key: "name", header: t("regPc.colName"),
      render: (k) => <strong>{k.label || t("regPc.unnamed")}</strong>,
    },
    {
      key: "connected", header: t("regPc.colConnected"),
      render: (k) => formatDate(k.created_at),
    },
    {
      key: "last", header: t("regPc.colLastUpload"),
      render: (k) => (k.last_used_at ? formatDateTime(k.last_used_at) : t("regPc.never")),
    },
    {
      key: "status", header: t("common.status"),
      render: (k) => (k.revoked
        ? <Pill tone="neutral">{t("regPc.revoked")}</Pill>
        : <Pill tone="accent">{t("regPc.active")}</Pill>),
    },
    {
      key: "actions", header: "", label: "",
      render: (k) => (k.revoked ? null : (
        <Button tone="danger" size="lg" onClick={() => setRevoking(k)}>
          {t("regPc.revoke")}
        </Button>
      )),
    },
  ];

  return (
    <Section title={t("regPc.title")}>
      <Card>
        <p className={styles.intro}>{t("regPc.intro")}</p>
        <Button
          size="lg" busy={pairBusy} disabled={pairBusy}
          onClick={() => { void onConnect(); }}
        >
          {pairing ? t("regPc.connectAgain") : t("regPc.connect")}
        </Button>
        {pairing && (
          <div className={styles.code}>
            <p className={styles.help}>{t("regPc.codeHelp")}</p>
            <Barcode
              value={pairing.code.replace(/-/g, "")}
              label={t("regPc.barcode", { code: pairing.code })}
            />
            <code className={styles.codeText}>{pairing.code}</code>
            <p className={styles.until}>
              {t("regPc.codeUntil", { time: formatTime(pairing.expires_at) })}
            </p>
          </div>
        )}
      </Card>
      <Card>
        <DataTable
          columns={columns}
          rows={keys.data?.keys}
          rowKey={(k) => k.id}
          isLoading={keys.isLoading}
          isError={keys.isError}
          error={keys.error}
          onRetry={() => { void keys.refetch(); }}
          errorMessage={t("regPc.loadFailed")}
          emptyTitle={t("regPc.none")}
          emptyBody={t("regPc.noneBody")}
        />
      </Card>
      <ConfirmDialog
        open={revoking !== null}
        title={t("regPc.revokeTitle")}
        message={t("regPc.revokeBody", {
          name: revoking?.label ? `"${revoking.label}"` : t("regPc.thisComputer"),
        })}
        confirmLabel={t("regPc.revoke")}
        confirmTone="danger"
        busy={revokeBusy}
        onConfirm={() => { void onRevoke(); }}
        onCancel={() => setRevoking(null)}
      />
    </Section>
  );
}

import { useState } from "react";

import { getAdvancedCode, renewAdvancedCode } from "../api/superadmin";
import { Button, Card, ConfirmDialog, Section, useToast } from "./ui";
import { ManagerCode } from "./ManagerCode";
import styles from "./ManagerCode.module.css";
import { canDo } from "../lib/access";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useT } from "../i18n";

/**
 * Account → Devices, for the superadmin (or staff with the box): the
 * one code that opens Advanced settings in DineroBook Manager on every
 * store computer (owner, 2026-12-27). It is fetched and shown only
 * when asked for, since this page is often open beside other people.
 */
export function AdvancedSettingsCode() {
  const t = useT();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const [code, setCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);

  async function onShow() {
    setBusy(true);
    try {
      setCode((await getAdvancedCode()).code);
    } catch (err) {
      toastApiError(err, t("advCode.showFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function onRenew() {
    setBusy(true);
    try {
      setCode((await renewAdvancedCode()).code);
      setAsking(false);
      toast({ message: t("advCode.newToast"), tone: "success" });
    } catch (err) {
      // Only the answer may be lost: the code on screen could be a dead one.
      setCode(null);
      setAsking(false);
      toastApiError(err, t("advCode.newFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title={t("advCode.title")} tip={t("advCode.intro")}>
      <Card>
        <div className={styles.buttons}>
          <Button
            size="lg" busy={busy && !asking} disabled={busy}
            onClick={() => { if (code) setCode(null); else void onShow(); }}
          >
            {code ? t("advCode.hide") : t("advCode.show")}
          </Button>
          {canDo("sa_advanced_code.update") && (
            <Button
              size="lg" tone="secondary" disabled={busy}
              onClick={() => setAsking(true)}
            >
              {t("advCode.new")}
            </Button>
          )}
        </div>
        {code && (
          <ManagerCode
            code={code}
            help={t("advCode.help")}
            barcodeLabel={t("advCode.barcode", { code })}
            note={t("advCode.note")}
          />
        )}
      </Card>
      <ConfirmDialog
        open={asking}
        title={t("advCode.newTitle")}
        message={t("advCode.newBody")}
        confirmLabel={t("advCode.new")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void onRenew(); }}
        onCancel={() => setAsking(false)}
      />
    </Section>
  );
}

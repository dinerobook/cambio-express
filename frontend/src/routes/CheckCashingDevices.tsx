import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { CameraView } from "../components/CameraView";
import { CheckSettingsTabs } from "../components/CheckSettingsTabs";
import { DeskColumns, DeskPage } from "../components/DeskPage";
import { GetCheckDesk } from "../components/GetCheckDesk";
import { PageCrumbs } from "../components/PageCrumbs";
import {
  Alert, Button, ButtonLink, Card, InfoList, InfoRow, Loading, PageHeader, Pill, SectionTitle,
} from "../components/ui";
import { useT, type MessageKey } from "../i18n";
import { canAccess } from "../lib/access";
import { listCameras, useCamera, type Camera } from "../lib/camera";
import {
  CHECK_DESK_INSTALLER, desktopAppInfo, inDesktopApp, restartDesktopApp, SCANNER_DRIVER_PAGE,
  scannerInfo, type ScannerProblem,
} from "../lib/scanner";
import styles from "./CheckCashing.module.css";

// Check cashing → Settings → Devices (/app/check-cashing/settings/devices):
// what is connected to this computer (owner, 2026-12-26). The check
// scanner with its model, or what is wrong and what to do; the cameras,
// with the one that takes the pictures; and the Windows app's version.
// Nothing here is the store's data, so it opens before the computer is
// activated too, and for a cashier.

const PROBLEMS: Record<ScannerProblem, MessageKey> = {
  looking: "devices.scannerLooking",
  no_driver: "devices.scannerNoDriver",
  bad_driver: "devices.scannerBadDriver",
  not_found: "devices.scannerNotFound",
  no_answer: "devices.scannerNoAnswer",
};

/** Look again by itself: often while it is missing, so plugging it in
 *  is enough. */
const LOOK_AGAIN = 6_000;
const STILL_THERE = 20_000;

export default function CheckCashingDevices() {
  const t = useT();
  const manager = canAccess("/check-cashing/settings");
  const app = inDesktopApp();
  return (
    <DeskPage anyComputer>
      <PageCrumbs current={manager ? t("devices.title") : undefined} />
      <PageHeader title={t("devices.title")} subtitle={t("devices.sub")} />
      <CheckSettingsTabs />
      <DeskColumns>
        <div className="ds-form">
          {app ? <ScannerCard /> : (
            <Card>
              <SectionTitle>{t("devices.scanner")}</SectionTitle>
              <p className={styles.note}>{t("devices.scannerNeedsApp")}</p>
              <GetCheckDesk />
            </Card>
          )}
          {app && <AppCard />}
        </div>
        <div className="ds-form"><CameraCard /></div>
      </DeskColumns>
    </DeskPage>
  );
}

function ScannerCard() {
  const t = useT();
  const scanner = useQuery({
    queryKey: ["desk-app", "scanner"],
    queryFn: scannerInfo,
    staleTime: 0,
    refetchInterval: (q) => (q.state.data?.ready ? STILL_THERE : LOOK_AGAIN),
  });
  const info = scanner.data;
  return (
    <Card>
      <SectionTitle>{t("devices.scanner")}</SectionTitle>
      {info === undefined ? <Loading /> : info === null ? <OldApp /> : (
        <div className={styles.stack}>
          <p>
            {info.ready
              ? <Pill tone="success" dot>{t("devices.connected")}</Pill>
              : <Pill tone="warning" dot>{t("devices.notConnected")}</Pill>}
          </p>
          {info.ready ? (
            <InfoList>
              <InfoRow label={t("devices.model")} value={info.model} />
              {info.serial && <InfoRow label={t("devices.serial")} value={info.serial} mono />}
              {info.firmware && <InfoRow label={t("devices.firmware")} value={info.firmware} mono />}
            </InfoList>
          ) : (
            <Alert tone="warning">{t(PROBLEMS[info.problem] ?? "devices.scannerNotFound")}</Alert>
          )}
          <div className={styles.actions}>
            <Button type="button" tone="secondary" busy={scanner.isFetching} onClick={() => void scanner.refetch()}>
              {t("devices.lookAgain")}
            </Button>
            {(info.problem === "no_driver" || info.problem === "bad_driver") && !info.ready && (
              <ButtonLink href={SCANNER_DRIVER_PAGE} target="_blank" rel="noreferrer">
                {t("desk.driver")}
              </ButtonLink>
            )}
          </div>
          <p className={styles.note}>{t("devices.worksWith")}</p>
        </div>
      )}
    </Card>
  );
}

/** The app from before it could answer these questions. */
function OldApp() {
  const t = useT();
  return (
    <div className={styles.stack}>
      <Alert tone="warning">{t("devices.oldApp")}</Alert>
      <div>
        <ButtonLink href={CHECK_DESK_INSTALLER}>{t("checkCashing.downloadApp")}</ButtonLink>
      </div>
    </div>
  );
}

function AppCard() {
  const t = useT();
  const app = useQuery({
    queryKey: ["desk-app", "info"],
    queryFn: desktopAppInfo,
    staleTime: 0,
    refetchInterval: 60_000,
  });
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  // The scanner card already says what to do with an old app.
  if (!app.data) return null;
  const { version, update } = app.data;

  async function restart() {
    setBusy(true); setFailed(false);
    const ok = await restartDesktopApp();
    // On success the window closes; nothing more to show.
    if (!ok) { setBusy(false); setFailed(true); }
  }

  return (
    <Card>
      <SectionTitle>{t("devices.app")}</SectionTitle>
      <div className={styles.stack}>
        <InfoList>
          <InfoRow label={t("devices.version")} value={version} mono />
        </InfoList>
        {update ? (
          <>
            <p>{t("devices.updateReady", { version: update })}</p>
            <div>
              <Button type="button" busy={busy} onClick={() => void restart()}>{t("devices.restart")}</Button>
            </div>
            {failed && <Alert tone="error">{t("devices.restartFailed")}</Alert>}
          </>
        ) : <p className={styles.note}>{t("devices.upToDate")}</p>}
      </div>
    </Card>
  );
}

function CameraCard() {
  const t = useT();
  const [found, setFound] = useState<Camera[] | null>(null);
  const [testing, setTesting] = useState(false);
  const camera = useCamera(testing);

  useEffect(() => {
    let gone = false;
    const look = () => {
      void listCameras().then((all) => { if (!gone) setFound(all); });
    };
    look();
    // A camera that is plugged in or taken out shows at once.
    navigator.mediaDevices?.addEventListener?.("devicechange", look);
    return () => {
      gone = true;
      navigator.mediaDevices?.removeEventListener?.("devicechange", look);
    };
  }, [camera.live]);

  return (
    <Card>
      <SectionTitle>{t("devices.camera")}</SectionTitle>
      {found === null ? <Loading /> : (
        <div className={styles.stack}>
          <p>
            {found.length > 0
              ? <Pill tone="success" dot>{t("devices.connected")}</Pill>
              : <Pill tone="neutral" dot>{t("devices.notConnected")}</Pill>}
          </p>
          {found.length > 0 ? (
            <InfoList>
              {found.map((c, i) => (
                <InfoRow
                  key={c.id || i}
                  label={t("devices.cameraNumber", { number: i + 1 })}
                  value={c.label || t("devices.cameraUnnamed")}
                />
              ))}
            </InfoList>
          ) : <p className={styles.note}>{t("devices.noCamera")}</p>}
          {testing && <CameraView camera={camera} noneText={t("devices.noCamera")} />}
          {(found.length > 0 || testing) && (
            <div>
              <Button type="button" tone="secondary" onClick={() => setTesting((on) => !on)}>
                {t(testing ? "devices.stopCamera" : "devices.testCamera")}
              </Button>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

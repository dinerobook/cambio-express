import { useMaintenanceStatus } from "../api/maintenance";
import { useT } from "../i18n";
import styles from "./MaintenanceBanner.module.css";

// The maintenance banner above every signed-in page (AppShell), and
// the same box as a preview on System → Maintenance. An empty message
// shows the default sentence, so the preview says exactly what people
// will read.

export function MaintenanceBannerBox({
  message, preview = false,
}: {
  message: string;
  preview?: boolean;
}) {
  const t = useT();
  return (
    <div
      role={preview ? undefined : "status"}
      className={preview ? `${styles.banner} ${styles.preview}` : styles.banner}
    >
      {message.trim() || t("shell.maintenance")}
    </div>
  );
}

export function MaintenanceBanner() {
  const { data } = useMaintenanceStatus();
  if (!data?.enabled) return null;
  return <MaintenanceBannerBox message={data.message} />;
}

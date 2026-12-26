import { useT } from "../i18n";
import type { useCamera } from "../lib/camera";
import styles from "./CheckPictures.module.css";
import { Alert, Field, Select } from "./ui";

/** The live picture of a `useCamera`, with which camera it is when the
 *  computer has more than one; or why there is none. */
export function CameraView({ camera, noneText }: {
  camera: ReturnType<typeof useCamera>;
  /** What to say without a camera. */
  noneText: string;
}) {
  const t = useT();
  const { cameras, problem, using, videoRef, pick } = camera;
  if (problem) {
    return (
      <Alert tone="warning">
        {problem === "blocked" ? t("checkCashing.cameraBlocked") : noneText}
      </Alert>
    );
  }
  return (
    <>
      {cameras.length > 1 && (
        <Field label={t("devices.useCamera")}>
          <Select value={using} onChange={(e) => pick(e.target.value)}>
            {cameras.map((c, i) => (
              <option key={c.id} value={c.id}>
                {c.label || t("devices.cameraNumber", { number: i + 1 })}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <video ref={videoRef} className={styles.video} muted playsInline />
    </>
  );
}

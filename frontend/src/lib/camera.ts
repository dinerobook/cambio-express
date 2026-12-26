// The camera that takes pictures in check cashing (IDs, the customer's
// photo, a check without the scanner). A counter PC may have several: the
// one picked is remembered on this computer (Settings → Devices, or in
// the camera popup).

import { useEffect, useRef, useState } from "react";

const CHOSEN_KEY = "db.check_camera";

export interface Camera {
  id: string;
  /** Empty until the camera was allowed once. */
  label: string;
}

export function chosenCamera(): string {
  try {
    return window.localStorage.getItem(CHOSEN_KEY) ?? "";
  } catch {
    return "";
  }
}

export function chooseCamera(id: string): void {
  try {
    window.localStorage.setItem(CHOSEN_KEY, id);
  } catch { /* kept for this page only */ }
}

export async function listCameras(): Promise<Camera[]> {
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    return devices
      .filter((d) => d.kind === "videoinput")
      .map((d) => ({ id: d.deviceId, label: d.label }));
  } catch {
    return [];
  }
}

export type CameraProblem = "none" | "blocked";

/** The live camera while `on`: put `videoRef` on a <video>. `pick`
 *  switches to another camera and remembers it. */
export function useCamera(on: boolean) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [live, setLive] = useState(false);
  const [problem, setProblem] = useState<CameraProblem | null>(null);
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [chosen, setChosen] = useState(chosenCamera);
  const [using, setUsing] = useState("");

  useEffect(() => {
    if (!on) return undefined;
    let stream: MediaStream | null = null;
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a fresh start each time the camera is turned on or changed
    setProblem(null);
    setLive(false);
    if (!navigator.mediaDevices?.getUserMedia) {
      setProblem("none");
      return undefined;
    }
    navigator.mediaDevices
      .getUserMedia({
        video: {
          width: { ideal: 1920 }, height: { ideal: 1080 },
          // Not "exact": one that was unplugged falls back to another.
          ...(chosen ? { deviceId: { ideal: chosen } } : {}),
        },
        audio: false,
      })
      .then(async (s) => {
        if (cancelled) { s.getTracks().forEach((tr) => tr.stop()); return; }
        stream = s;
        if (videoRef.current) {
          videoRef.current.srcObject = s;
          void videoRef.current.play().catch(() => undefined);
        }
        setLive(true);
        setUsing(s.getVideoTracks?.()[0]?.getSettings?.().deviceId ?? "");
        const all = await listCameras();
        if (!cancelled) setCameras(all);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const name = err instanceof DOMException ? err.name : "";
        setProblem(name === "NotAllowedError" ? "blocked" : "none");
      });
    return () => {
      cancelled = true;
      stream?.getTracks().forEach((tr) => tr.stop());
    };
  }, [on, chosen]);

  return {
    videoRef, problem, cameras, using,
    live: on && live,
    pick(id: string) {
      chooseCamera(id);
      setChosen(id);
    },
  };
}

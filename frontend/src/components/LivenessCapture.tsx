import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, BadgeCheck, Camera, CameraOff, LoaderCircle, RefreshCw, ScanFace, ShieldCheck, Upload } from "lucide-react";
import { requestChallenge, type LivenessCapture as LivenessFrames, type LivenessMode } from "../api/client";
import { useCamera } from "../hooks/useCamera";
import { readableError } from "../utils/errors";

export type CaptureResult = {
  image: File;
  liveness: LivenessFrames | null;
};

type Phase = "idle" | "camera" | "turning" | "done";

type Props = {
  memberCode: string;
  livenessMode: LivenessMode;
  value: CaptureResult | null;
  onChange: (value: CaptureResult | null) => void;
  disabled?: boolean;
};

const TURN_FRAMES = 3;
const FRAME_GAP_MS = 380;
const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

export function LivenessCapture({ memberCode, livenessMode, value, onChange, disabled = false }: Props) {
  const camera = useCamera();
  const inputRef = useRef<HTMLInputElement>(null);
  const cancelled = useRef(false);
  const [phase, setPhase] = useState<Phase>(value ? "done" : "idle");
  const [direction, setDirection] = useState<"left" | "right">("left");
  const [countdown, setCountdown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const livenessOn = livenessMode !== "off";

  useEffect(() => () => { cancelled.current = true; }, []);

  // Permission denied or no camera: fall back to the start view, which shows the reason.
  useEffect(() => {
    if (phase === "camera" && camera.status === "error") setPhase("idle");
  }, [phase, camera.status]);

  useEffect(() => {
    if (!value) {
      setPreview(null);
      if (phase === "done") setPhase("idle");
      return;
    }
    const url = URL.createObjectURL(value.image);
    setPreview(url);
    setPhase("done");
    return () => URL.revokeObjectURL(url);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  async function openCamera() {
    setError(null);
    setPhase("camera");
    await camera.start();
  }

  function cancelCamera() {
    camera.stop();
    setPhase("idle");
  }

  async function runScan() {
    if (livenessOn && !memberCode.trim()) {
      setError("Enter your member ID first so we can prepare your live check.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const straight = await camera.captureFrame("straight");
      if (!straight) throw new Error("The camera frame could not be captured. Try again.");
      if (!livenessOn) {
        camera.stop();
        onChange({ image: straight, liveness: null });
        return;
      }
      const challenge = await requestChallenge(memberCode.trim());
      if (cancelled.current) return;
      setDirection(challenge.direction);
      setPhase("turning");
      for (let second = 3; second > 0; second -= 1) {
        setCountdown(second);
        await sleep(700);
        if (cancelled.current) return;
      }
      setCountdown(0);
      const frames: File[] = [];
      for (let index = 0; index < TURN_FRAMES; index += 1) {
        const frame = await camera.captureFrame(`turn-${index + 1}`);
        if (frame) frames.push(frame);
        await sleep(FRAME_GAP_MS);
      }
      camera.stop();
      if (!frames.length) throw new Error("The head-turn frames could not be captured. Try again.");
      onChange({ image: straight, liveness: { challengeId: challenge.challenge_id, turnFrames: frames } });
    } catch (caught) {
      camera.stop();
      setPhase("idle");
      setError(readableError(caught));
    } finally {
      setBusy(false);
    }
  }

  function acceptUpload(file: File | undefined) {
    if (!file || !file.type.startsWith("image/")) return;
    camera.stop();
    onChange({ image: file, liveness: null });
  }

  function reset() {
    onChange(null);
    setPhase("idle");
    setError(null);
  }

  if (phase === "done" && value && preview) {
    return (
      <div className="capture-card capture-card-ready">
        <div className="capture-preview">
          <img src={preview} alt="Your captured face" className={value.liveness ? "mirrored" : undefined} />
          <span className="scan-corner scan-corner-tl" />
          <span className="scan-corner scan-corner-tr" />
          <span className="scan-corner scan-corner-bl" />
          <span className="scan-corner scan-corner-br" />
          <span className="capture-ready-badge">
            {value.liveness ? <><ShieldCheck size={15} /> Live check captured</> : <><BadgeCheck size={15} /> Photo ready</>}
          </span>
        </div>
        <div className="capture-footer">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-white">
              {value.liveness ? `Straight photo + ${value.liveness.turnFrames.length} head-turn frames` : value.image.name}
            </p>
            <p className="text-xs text-muted">
              {value.liveness ? "High assurance: proves a live person, not a printed photo." : "Standard assurance: a still photo cannot prove liveness."}
            </p>
          </div>
          <button type="button" className="button-secondary" disabled={disabled} onClick={reset}>
            <RefreshCw size={15} /> Retake
          </button>
        </div>
      </div>
    );
  }

  if (phase === "camera" || phase === "turning") {
    const Arrow = direction === "left" ? ArrowLeft : ArrowRight;
    return (
      <div className="capture-card">
        <div className="capture-preview capture-camera">
          <video ref={camera.videoRef} playsInline muted aria-label="Live camera preview" />
          <div className={`face-guide ${phase === "turning" ? `face-guide-turn-${direction}` : ""}`} aria-hidden="true" />
          {camera.status === "requesting" && (
            <div className="capture-overlay">
              <LoaderCircle className="animate-spin text-mint" size={30} />
              <span>Waiting for camera permission…</span>
            </div>
          )}
          {phase === "camera" && camera.status === "ready" && (
            <div className="liveness-hint">Look straight at the camera</div>
          )}
          {phase === "turning" && (
            <div className="liveness-prompt" aria-live="assertive">
              <span className={`liveness-arrow liveness-arrow-${direction}`}><Arrow size={34} /></span>
              <strong>Slowly turn your head to your {direction}</strong>
              <small>{countdown > 0 ? `Capturing in ${countdown}…` : "Hold it there…"}</small>
            </div>
          )}
        </div>
        <div className="capture-footer">
          <p className="text-sm text-muted">
            {livenessOn
              ? "We take one straight photo, then ask you to turn your head. This proves a live person is present."
              : "Center your face inside the guide and look directly at the camera."}
          </p>
          <div className="flex shrink-0 gap-2">
            <button type="button" className="button-secondary" onClick={cancelCamera} disabled={busy}>Cancel</button>
            <button type="button" className="button-primary" disabled={camera.status !== "ready" || busy || disabled} onClick={runScan}>
              {busy ? <LoaderCircle className="animate-spin" size={17} /> : <ScanFace size={17} />}
              {busy ? "Scanning…" : livenessOn ? "Start live scan" : "Capture"}
            </button>
          </div>
        </div>
        {error && <div className="capture-warning" role="alert"><CameraOff size={17} /> <span>{error}</span></div>}
      </div>
    );
  }

  return (
    <div className="capture-card">
      <div className="capture-empty">
        <span className="capture-icon"><ScanFace size={28} /></span>
        <div>
          <h3 className="text-lg font-semibold text-white">Scan your face</h3>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-muted">
            {livenessOn
              ? "Use your camera for a live check: one straight photo, then a quick head turn when prompted."
              : "Use a clear, front-facing image with one person in frame."}
          </p>
        </div>
        <div className="mt-5 flex flex-wrap justify-center gap-3">
          <button type="button" className="button-primary" disabled={disabled} onClick={openCamera}>
            <Camera size={17} /> Use camera
          </button>
          {livenessMode !== "required" && (
            <button type="button" className="button-secondary" disabled={disabled} onClick={() => inputRef.current?.click()}>
              <Upload size={17} /> Upload photo
            </button>
          )}
        </div>
        <p className="mt-4 text-xs text-faint">
          {livenessMode === "required" ? "A live camera check is required on this server." : "Uploads work too, but only a live camera check gives high assurance."}
        </p>
      </div>
      {(error || camera.error) && (
        <div className="capture-warning" role="alert"><CameraOff size={17} /> <span>{error || camera.error}</span></div>
      )}
      <input
        ref={inputRef}
        className="sr-only"
        type="file"
        accept="image/jpeg,image/png,image/webp"
        onChange={(event) => { acceptUpload(event.target.files?.[0]); event.target.value = ""; }}
      />
    </div>
  );
}

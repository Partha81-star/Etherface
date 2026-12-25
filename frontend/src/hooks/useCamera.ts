import { useCallback, useEffect, useRef, useState } from "react";

export type CameraStatus = "idle" | "requesting" | "ready" | "error";

export function useCamera() {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  // Bumped by every start/stop so a slow permission prompt cannot revive a cancelled camera.
  const generation = useRef(0);
  const [status, setStatus] = useState<CameraStatus>("idle");
  const [error, setError] = useState<string | null>(null);

  const stop = useCallback(() => {
    generation.current += 1;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setStatus("idle");
  }, []);

  const start = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("Camera access is not supported in this browser. Upload a photo instead.");
      setStatus("error");
      return;
    }
    const run = ++generation.current;
    setStatus("requesting");
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      // The <video> element may mount a frame or two after the stream arrives.
      let video = videoRef.current;
      for (let attempt = 0; !video && attempt < 30 && run === generation.current; attempt += 1) {
        await new Promise((resolve) => window.requestAnimationFrame(resolve));
        video = videoRef.current;
      }
      if (!video || run !== generation.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      video.srcObject = stream;
      await video.play();
      setStatus("ready");
    } catch {
      if (run !== generation.current) return;
      setError("Camera permission was denied or the camera is unavailable. You can upload a photo instead.");
      setStatus("error");
    }
  }, []);

  /** Grab the current frame (unmirrored) without stopping the camera. */
  const captureFrame = useCallback(async (label = "face-capture"): Promise<File | null> => {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return null;
    const scale = Math.min(1, 1280 / Math.max(video.videoWidth, video.videoHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    const context = canvas.getContext("2d");
    if (!context) return null;
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", 0.9),
    );
    if (!blob) return null;
    return new File([blob], `${label}-${Date.now()}.jpg`, { type: "image/jpeg" });
  }, []);

  const capture = useCallback(async (): Promise<File | null> => {
    const file = await captureFrame();
    if (file) stop();
    return file;
  }, [captureFrame, stop]);

  useEffect(() => stop, [stop]);

  return { videoRef, status, error, start, stop, capture, captureFrame };
}

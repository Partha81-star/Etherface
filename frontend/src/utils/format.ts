const FAILURE_LABELS: Record<string, string> = {
  FACE_AUTH_FAILED: "Face did not match",
  FACE_NOT_FOUND: "No face detected",
  MULTIPLE_FACES: "Multiple faces in frame",
  FACE_TOO_SMALL: "Face too far away",
  FACE_TOO_DARK: "Image too dark",
  FACE_OVEREXPOSED: "Image overexposed",
  FACE_TOO_BLURRY: "Image too blurry",
  FACE_NOT_FRONTAL: "Not facing the camera",
  INVALID_FACE_IMAGE: "Unreadable image",
  LIVENESS_REQUIRED: "Live check required",
  LIVENESS_EXPIRED: "Live check expired",
  LIVENESS_NO_TURN: "Head turn not detected",
  LIVENESS_WRONG_DIRECTION: "Turned the wrong way",
  LIVENESS_FACE_CHANGED: "Face changed mid-check",
  LIVENESS_NOT_FRONTAL: "Live check: not frontal",
  LIVENESS_UNSUPPORTED: "Live check unsupported",
};

export function describeFailure(code: string | null | undefined): string {
  if (!code) return "Attempt failed";
  return FAILURE_LABELS[code] || code.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

export function formatRelative(value: string | Date): string {
  const date = typeof value === "string" ? new Date(value) : value;
  const seconds = Math.round((date.getTime() - Date.now()) / 1000);
  const absolute = Math.abs(seconds);
  for (const [unit, size] of UNITS) {
    if (absolute >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return absolute < 30 ? "just now" : relative.format(seconds, "second");
}

/** "1 active member", "3 active members". */
export function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : pluralForm}`;
}

export function shortHash(value: string | null | undefined, size = 6): string {
  if (!value) return "—";
  return value.length <= size * 2 + 2 ? value : `${value.slice(0, size + 2)}…${value.slice(-size)}`;
}

export function formatDuration(totalSeconds: number): string {
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  if (hours) return `${hours}h ${minutes}m`;
  if (minutes) return `${minutes}m`;
  return `${totalSeconds}s`;
}

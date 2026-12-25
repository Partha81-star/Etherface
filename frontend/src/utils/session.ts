import type { FaceAuthentication } from "../api/client";

export const AUTH_RESULT_KEY = "etherface_member_last_auth";

export type StoredAuthResult = {
  liveness: string;
  assurance: "high" | "standard";
  match_score: number;
  match_threshold: number;
};

export function storeAuthResult(result: FaceAuthentication): void {
  const stored: StoredAuthResult = {
    liveness: result.liveness,
    assurance: result.assurance,
    match_score: result.match_score,
    match_threshold: result.match_threshold,
  };
  sessionStorage.setItem(AUTH_RESULT_KEY, JSON.stringify(stored));
}

export function readAuthResult(): StoredAuthResult | null {
  try {
    const raw = sessionStorage.getItem(AUTH_RESULT_KEY);
    return raw ? (JSON.parse(raw) as StoredAuthResult) : null;
  } catch {
    return null;
  }
}

export function clearAuthResult(): void {
  sessionStorage.removeItem(AUTH_RESULT_KEY);
}

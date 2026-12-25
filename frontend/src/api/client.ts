export type Member = {
  id: number;
  member_code: string;
  full_name: string;
  email: string;
  department: string | null;
  is_active: boolean;
  face_provider: string;
  encoding_version: string;
  consent_confirmed_at: string;
  enrolled_at: string;
  last_authenticated_at: string | null;
  successful_auth_count: number;
  is_demo: boolean;
  expires_at: string | null;
  needs_reenrollment: boolean;
};

export type AdminSession = {
  access_token: string;
  token_type: "bearer";
  expires_at: string;
  admin_name: string;
  admin_email: string;
};

export type AdminProfile = {
  name: string;
  email: string;
  role: "admin";
};

export type MemberList = { items: Member[]; total: number };

export type Liveness = "passed" | "failed" | "skipped" | "off";

export type AuthenticationAttempt = {
  id: number;
  status: "success" | "failed";
  member_code: string | null;
  member_name: string | null;
  attempted_at: string;
  failure_code: string | null;
  liveness: Liveness | null;
  match_score: number | null;
};

export type DailyActivity = { day: string; success: number; failed: number };

export type AdminOverview = {
  total_members: number;
  active_members: number;
  authentications_today: number;
  successful_today: number;
  demo_members: number;
  liveness_verified_today: number;
  needs_reenrollment: number;
  recent_attempts: AuthenticationAttempt[];
  daily_activity: DailyActivity[];
};

export type FaceAuthentication = {
  access_token: string;
  token_type: "bearer";
  expires_at: string;
  authenticated: true;
  member: Member;
  authenticated_at: string;
  match_score: number;
  match_threshold: number;
  liveness: Liveness;
  assurance: "high" | "standard";
};

export type CurrentMember = {
  member: Member;
  session_expires_at: string;
  session_started_at: string;
};

export type LivenessMode = "off" | "optional" | "required";

export type PublicSummary = {
  active_members: number;
  face_backend: string;
  authentication_mode: "member_id_and_face";
  liveness_mode: LivenessMode;
  demo_mode: boolean;
  admin_demo_credentials: boolean;
};

export type ChainStatus = {
  mode: string;
  connected: boolean;
  network: string | null;
  chain_id: number | null;
  contract_address: string | null;
  persistent: boolean;
  detail: string | null;
};

export type SystemStatus = {
  status: "ok" | "degraded";
  version: string;
  database: string;
  database_ok: boolean;
  face_backend: string;
  face_model: string;
  liveness_mode: LivenessMode;
  demo_mode: boolean;
  chain: ChainStatus;
  uptime_seconds: number;
};

export type LivenessChallenge = {
  challenge_id: string;
  direction: "left" | "right";
  expires_at: string;
};

export type DemoEnrollment = {
  member_code: string;
  display_name: string;
  expires_at: string;
  replaced_previous: boolean;
};

export type LedgerEvent = {
  sequence: number;
  event_type: string;
  payload: Record<string, string | number | boolean | null>;
  prev_hash: string;
  event_hash: string;
  created_at: string;
  anchored: boolean;
};

export type ChainAnchor = {
  ledger_sequence: number;
  head_hash: string;
  tx_hash: string;
  block_number: number;
  chain_id: number;
  network: string;
  contract_address: string;
  anchored_at: string;
  explorer_url: string | null;
  status: string;
};

export type LedgerIntegrity = {
  valid: boolean;
  checked: number;
  first_invalid_sequence: number | null;
  reason: string | null;
};

export type Ledger = {
  total_events: number;
  head_sequence: number | null;
  head_hash: string | null;
  integrity: LedgerIntegrity;
  unanchored_events: number;
  events: LedgerEvent[];
  anchors: ChainAnchor[];
  chain: ChainStatus;
};

export type AnchorVerification = {
  ledger_sequence: number;
  head_hash: string;
  status: "verified" | "mismatch" | "not_found" | "unavailable" | "ledger_missing";
  detail: string;
};

export type LedgerVerification = {
  integrity: LedgerIntegrity;
  anchors: AnchorVerification[];
  verified_at: string;
};

export type EnrollmentInput = {
  memberCode: string;
  fullName: string;
  email: string;
  department: string;
  consentConfirmed: boolean;
  image: File;
};

type ApiErrorBody = { detail?: string; code?: string };

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, body: ApiErrorBody) {
    super(body.detail || "The request could not be completed.");
    this.status = status;
    this.code = body.code || "UNKNOWN_ERROR";
  }
}

const baseUrl = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
export const ADMIN_TOKEN_KEY = "etherface_admin_session";
export const MEMBER_TOKEN_KEY = "etherface_member_session";

const RETRYABLE_STATUS = new Set([502, 503, 504]);
const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

type WakeListener = (waking: boolean) => void;
const wakeListeners = new Set<WakeListener>();

/** Notified when requests start/stop waiting for a sleeping server to boot. */
export function onServerWake(listener: WakeListener): () => void {
  wakeListeners.add(listener);
  return () => wakeListeners.delete(listener);
}

function emitWake(waking: boolean) {
  wakeListeners.forEach((listener) => listener(waking));
}

async function request<T>(path: string, options?: RequestInit, token?: string | null): Promise<T> {
  const headers = new Headers(options?.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);

  // Free hosting puts the API to sleep when idle. A sleeping server either holds
  // the request while it boots (slow response) or the proxy answers with a
  // gateway error. Show a "waking up" state and retry gateway/network errors
  // with backoff for up to ~90 seconds. Errors produced by the API itself carry
  // a JSON `code` and are never retried.
  const deadline = Date.now() + 90_000;
  let delay = 1_500;
  let waking = false;
  const markWaking = () => {
    if (!waking) {
      waking = true;
      emitWake(true);
    }
  };
  const slowTimer = window.setTimeout(markWaking, 4_000);
  try {
    for (;;) {
      let response: Response;
      try {
        response = await fetch(`${baseUrl}${path}`, { ...options, headers });
      } catch {
        if (Date.now() > deadline) {
          throw new ApiError(0, {
            detail: "The server could not be reached. Check your connection and try again.",
            code: "NETWORK_ERROR",
          });
        }
        markWaking();
        await sleep(delay);
        delay = Math.min(delay * 1.5, 6_000);
        continue;
      }
      if (response.ok) return (await response.json()) as T;

      const text = await response.text();
      let body: ApiErrorBody | null = null;
      try {
        body = JSON.parse(text) as ApiErrorBody;
      } catch {
        body = null;
      }
      const fromApi = Boolean(body?.code);
      if (!fromApi && RETRYABLE_STATUS.has(response.status) && Date.now() < deadline) {
        markWaking();
        await sleep(delay);
        delay = Math.min(delay * 1.5, 6_000);
        continue;
      }
      throw new ApiError(response.status, body ?? { detail: response.statusText });
    }
  } finally {
    window.clearTimeout(slowTimer);
    if (waking) emitWake(false);
  }
}

/** Downscale and re-encode an image so uploads stay small and fast. */
export async function prepareImage(file: File, maxSide = 1280): Promise<File> {
  if (!file.type.startsWith("image/")) return file;
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" } as ImageBitmapOptions);
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    if (scale === 1 && file.size < 1_500_000) {
      bitmap.close();
      return file;
    }
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    if (!blob) return file;
    return new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" });
  } catch {
    return file;
  }
}

export function resolveApiUrl(path: string): string {
  return path.startsWith("http") ? path : `${baseUrl}${path}`;
}

export async function pingHealth(timeoutMs = 4_000): Promise<boolean> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${baseUrl}/health`, { signal: controller.signal, cache: "no-store" });
    return response.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

export async function getPublicSummary(): Promise<PublicSummary> {
  return request<PublicSummary>("/api/public/summary");
}

export async function getSystemStatus(): Promise<SystemStatus> {
  return request<SystemStatus>("/api/system/status");
}

export async function loginAdmin(email: string, password: string): Promise<AdminSession> {
  return request<AdminSession>("/api/admin/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
}

export async function getAdminProfile(token: string): Promise<AdminProfile> {
  return request<AdminProfile>("/api/admin/me", undefined, token);
}

export async function getAdminOverview(token: string): Promise<AdminOverview> {
  return request<AdminOverview>("/api/admin/overview", undefined, token);
}

export async function listAttempts(token: string, limit = 50): Promise<AuthenticationAttempt[]> {
  return request<AuthenticationAttempt[]>(`/api/admin/authentication-attempts?limit=${limit}`, undefined, token);
}

export async function listMembers(
  token: string,
  search = "",
  status: "all" | "active" | "inactive" = "all",
): Promise<MemberList> {
  const query = new URLSearchParams({ status, limit: "250" });
  if (search.trim()) query.set("search", search.trim());
  return request<MemberList>(`/api/admin/members?${query.toString()}`, undefined, token);
}

export async function enrollMember(token: string, input: EnrollmentInput): Promise<Member> {
  const form = new FormData();
  form.append("member_code", input.memberCode);
  form.append("full_name", input.fullName);
  form.append("email", input.email);
  form.append("department", input.department);
  form.append("consent_confirmed", String(input.consentConfirmed));
  form.append("image", await prepareImage(input.image));
  return request<Member>("/api/admin/members", { method: "POST", body: form }, token);
}

export async function reenrollMember(token: string, memberId: number, image: File): Promise<Member> {
  const form = new FormData();
  form.append("consent_confirmed", "true");
  form.append("image", await prepareImage(image));
  return request<Member>(`/api/admin/members/${memberId}/face`, { method: "POST", body: form }, token);
}

export async function deleteMember(token: string, memberId: number): Promise<{ detail: string }> {
  return request<{ detail: string }>(`/api/admin/members/${memberId}`, { method: "DELETE" }, token);
}

export async function setMemberStatus(
  token: string,
  memberId: number,
  isActive: boolean,
): Promise<Member> {
  return request<Member>(`/api/admin/members/${memberId}/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_active: isActive }),
  }, token);
}

export async function getLedger(token: string): Promise<Ledger> {
  return request<Ledger>("/api/admin/ledger", undefined, token);
}

export async function anchorLedger(token: string): Promise<ChainAnchor> {
  return request<ChainAnchor>("/api/admin/ledger/anchor", { method: "POST" }, token);
}

export async function verifyLedger(token: string): Promise<LedgerVerification> {
  return request<LedgerVerification>("/api/admin/ledger/verify", { method: "POST" }, token);
}

export async function requestChallenge(memberCode: string): Promise<LivenessChallenge> {
  return request<LivenessChallenge>("/api/auth/challenge", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ member_code: memberCode }),
  });
}

export type LivenessCapture = { challengeId: string; turnFrames: File[] };

export async function authenticateMember(
  memberCode: string,
  image: File,
  liveness?: LivenessCapture | null,
): Promise<FaceAuthentication> {
  const form = new FormData();
  form.append("member_code", memberCode);
  form.append("image", await prepareImage(image));
  if (liveness) {
    form.append("challenge_id", liveness.challengeId);
    for (const frame of liveness.turnFrames) form.append("turn_images", frame);
  }
  return request<FaceAuthentication>("/api/auth/face", { method: "POST", body: form });
}

export async function getCurrentMember(token: string): Promise<CurrentMember> {
  return request<CurrentMember>("/api/auth/me", undefined, token);
}

export async function getMemberActivity(token: string): Promise<{ items: AuthenticationAttempt[] }> {
  return request<{ items: AuthenticationAttempt[] }>("/api/auth/me/activity", undefined, token);
}

export async function demoEnroll(displayName: string, image: File): Promise<DemoEnrollment> {
  const form = new FormData();
  form.append("display_name", displayName);
  form.append("consent_confirmed", "true");
  form.append("image", await prepareImage(image));
  return request<DemoEnrollment>("/api/demo/enroll", { method: "POST", body: form });
}

export async function logoutSession(token: string): Promise<void> {
  await request<{ detail: string }>("/api/auth/logout", { method: "POST" }, token);
}

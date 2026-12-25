import { FormEvent, useState } from "react";
import { ArrowRight, BadgeCheck, Fingerprint, LoaderCircle, LockKeyhole, ScanFace, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { authenticateMember, type FaceAuthentication } from "../api/client";
import { AppHeader } from "../components/AppHeader";
import { LivenessCapture, type CaptureResult } from "../components/LivenessCapture";
import { useServer } from "../context/ServerContext";
import { readableError } from "../utils/errors";
import { plural } from "../utils/format";

type Props = {
  navigate: (path: string) => void;
  onAuthenticated: (result: FaceAuthentication) => void;
};

function initialCode(): string {
  const code = new URLSearchParams(window.location.search).get("code") || "";
  return code.toUpperCase().slice(0, 40);
}

export function UserLoginPage({ navigate, onAuthenticated }: Props) {
  const { summary, state } = useServer();
  const [memberCode, setMemberCode] = useState(initialCode);
  const [capture, setCapture] = useState<CaptureResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const livenessMode = summary?.liveness_mode ?? "optional";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!capture || !memberCode.trim()) return;
    setBusy(true);
    setError(null);
    try {
      onAuthenticated(await authenticateMember(memberCode, capture.image, capture.liveness));
    } catch (caught) {
      setError(readableError(caught));
      setCapture(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app-shell">
      <AppHeader navigate={navigate} currentPortal="user" />
      <main className="login-workspace">
        <section className="login-heading">
          <div>
            <p className="eyebrow text-mint">Member authentication</p>
            <h1>Welcome back. Let’s verify it’s you.</h1>
            <p>Enter the member ID provided by your administrator, then complete a quick live face scan.</p>
          </div>
          <div className="service-state">
            <span className={state === "online" ? "status-dot" : "status-dot status-dot-wait"} />
            <div>
              <strong>{state === "online" ? "Service ready" : "Connecting…"}</strong>
              <small>{summary ? `${plural(summary.active_members, "active member")} · ${summary.face_backend}` : "Checking the directory"}</small>
            </div>
          </div>
        </section>

        <form onSubmit={submit} className="login-grid">
          <aside className="login-details">
            <div className="step-heading"><span>1</span><div><strong>Identify your account</strong><small>This narrows the scan to your enrolled template.</small></div></div>
            <label className="field-label mt-6">
              <span>Member ID</span>
              <span className="input-with-icon">
                <BadgeCheck size={18} />
                <input className="text-input" value={memberCode} onChange={(event) => setMemberCode(event.target.value.toUpperCase())} placeholder="e.g. EMP-1042" autoComplete="username" maxLength={40} required />
              </span>
            </label>
            <div className="privacy-card">
              <LockKeyhole size={19} />
              <div><strong>Your image is temporary</strong><p>Login captures are compared in memory and discarded. Only an anonymous audit entry is kept, and nothing about you is written on-chain.</p></div>
            </div>
            {livenessMode === "off" ? (
              <div className="security-note">
                <ShieldAlert size={18} />
                <p>Liveness checks are disabled on this server, so a printed photo could pass. Do not rely on it alone for high-security access.</p>
              </div>
            ) : (
              <div className="security-note security-note-good">
                <ShieldCheck size={18} />
                <p>A random head-turn challenge proves a live person is in front of the camera, which a printed photo cannot fake.</p>
              </div>
            )}
            {summary?.demo_mode && (
              <button type="button" className="demo-link" onClick={() => navigate("/demo")}>
                <Sparkles size={16} /> No member ID? Create a free demo ID
              </button>
            )}
          </aside>

          <section className="login-capture">
            <div className="step-heading"><span>2</span><div><strong>Scan your face</strong><small>Use even lighting and remove anything covering your face.</small></div></div>
            <div className="mt-6">
              <LivenessCapture
                memberCode={memberCode}
                livenessMode={livenessMode}
                value={capture}
                onChange={(value) => { setCapture(value); setError(null); }}
                disabled={busy}
              />
            </div>
            {busy && (
              <div className="scan-progress" aria-live="polite">
                <span className="scan-progress-icon"><ScanFace size={24} /></span>
                <div><strong>Checking your face…</strong><p>Comparing this capture only with the template for {memberCode || "your member ID"}{capture?.liveness ? " and verifying the head turn" : ""}.</p></div>
              </div>
            )}
            {error && (
              <div className="auth-error" role="alert">
                <Fingerprint size={20} />
                <div><strong>We couldn’t verify your identity</strong><p>{error}</p></div>
              </div>
            )}
            <button className="button-primary login-submit" type="submit" disabled={busy || !capture || !memberCode.trim()}>
              {busy ? <LoaderCircle className="animate-spin" size={18} /> : <Fingerprint size={18} />}
              {busy ? "Authenticating…" : "Authenticate and sign in"}
              {!busy && <ArrowRight size={18} />}
            </button>
          </section>
        </form>
      </main>
    </div>
  );
}

import { useEffect, useState } from "react";
import { ArrowRight, Blocks, Camera, Cpu, Database, LockKeyhole, ScanFace, ShieldCheck, Sparkles, UserPlus, UserRound } from "lucide-react";
import { getSystemStatus, type SystemStatus } from "../api/client";
import { AppHeader } from "../components/AppHeader";
import { useServer } from "../context/ServerContext";
import { plural } from "../utils/format";

export function PortalHome({ navigate }: { navigate: (path: string) => void }) {
  const { summary, state } = useServer();
  const [status, setStatus] = useState<SystemStatus | null>(null);

  useEffect(() => {
    if (state !== "online") return;
    getSystemStatus().then(setStatus).catch(() => setStatus(null));
  }, [state]);

  const ready = state === "online";
  return (
    <div className="app-shell">
      <AppHeader navigate={navigate} />
      <main className="portal-home">
        <section className="portal-intro">
          <div className="intro-copy">
            <p className="eyebrow text-mint">Face authentication · blockchain-anchored audit</p>
            <h1>Your face is the key. Your member ID keeps it private.</h1>
            <p className="intro-lede">Administrators enroll approved members once. Members sign in with their ID and a live face scan, and every security event is sealed in a tamper-evident ledger anchored on an EVM blockchain.</p>
            <div className="trust-row">
              <span><LockKeyhole size={16} /> Photos never stored</span>
              <span><ScanFace size={16} /> Head-turn liveness check</span>
              <span><ShieldCheck size={16} /> One-to-one matching</span>
              <span><Database size={16} /> {summary ? plural(summary.active_members, "active member") : "Checking directory"}</span>
            </div>
          </div>
          <div className="biometric-visual" aria-hidden="true">
            <div className="biometric-radar">
              <span className="radar-ring radar-ring-one" />
              <span className="radar-ring radar-ring-two" />
              <span className="radar-ring radar-ring-three" />
              <span className="radar-sweep" />
              <Camera size={42} />
            </div>
            <div className="visual-label">
              <span className={ready ? "status-dot" : "status-dot status-dot-wait"} />
              {ready ? "Authentication service ready" : "Connecting to the service…"}
            </div>
          </div>
        </section>

        <section className={summary?.demo_mode ? "portal-choices portal-choices-three" : "portal-choices"} aria-label="Choose a portal">
          {summary?.demo_mode && (
            <button type="button" className="portal-choice portal-choice-demo" onClick={() => navigate("/demo")}>
              <span className="portal-choice-icon"><Sparkles size={25} /></span>
              <span className="portal-choice-copy">
                <small>New here? Start with this</small>
                <strong>Try the live demo</strong>
                <span>Enroll your own face with a temporary ID, then sign in. Auto-erased after 24 hours.</span>
              </span>
              <span className="portal-choice-arrow"><ArrowRight size={20} /></span>
            </button>
          )}
          <button type="button" className="portal-choice portal-choice-primary" onClick={() => navigate("/login")}>
            <span className="portal-choice-icon"><UserRound size={25} /></span>
            <span className="portal-choice-copy">
              <small>For registered members</small>
              <strong>Sign in with your face</strong>
              <span>Enter your member ID, complete a live scan, and continue to your account.</span>
            </span>
            <span className="portal-choice-arrow"><ArrowRight size={20} /></span>
          </button>
          <button type="button" className="portal-choice" onClick={() => navigate("/admin")}>
            <span className="portal-choice-icon"><UserPlus size={25} /></span>
            <span className="portal-choice-copy">
              <small>Restricted access</small>
              <strong>Open the admin portal</strong>
              <span>Enroll members, manage access, audit activity, and anchor the ledger on-chain.</span>
            </span>
            <span className="portal-choice-arrow"><ArrowRight size={20} /></span>
          </button>
        </section>

        <section className="system-strip" aria-label="System status">
          <div><Cpu size={16} /><span>Face model</span><strong>{status?.face_backend ?? summary?.face_backend ?? "…"}</strong></div>
          <div><ScanFace size={16} /><span>Liveness</span><strong>{status ? (status.liveness_mode === "off" ? "Disabled" : status.liveness_mode === "required" ? "Required" : "Head-turn challenge") : "…"}</strong></div>
          <div><Database size={16} /><span>Database</span><strong>{status ? (status.database === "postgresql" ? "PostgreSQL" : "SQLite") : "…"}</strong></div>
          <div>
            <Blocks size={16} /><span>Ledger anchor</span>
            <strong>{status ? (status.chain.connected ? status.chain.network : "Offline") : "…"}</strong>
          </div>
        </section>

        <p className="demo-notice">EtherFace is a portfolio prototype. Liveness checks raise the bar against printed photos but are not certified presentation-attack detection. Pair with MFA before protecting anything sensitive.</p>
      </main>
    </div>
  );
}

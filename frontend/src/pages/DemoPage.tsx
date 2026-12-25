import { FormEvent, useState } from "react";
import { ArrowRight, CheckCircle2, Clock3, Copy, LoaderCircle, ShieldCheck, Sparkles, Trash2, UserRound } from "lucide-react";
import { demoEnroll, type DemoEnrollment } from "../api/client";
import { AppHeader } from "../components/AppHeader";
import { FaceCapture } from "../components/FaceCapture";
import { useServer } from "../context/ServerContext";
import { useToast } from "../context/ToastContext";
import { readableError } from "../utils/errors";
import { formatRelative } from "../utils/format";

export function DemoPage({ navigate }: { navigate: (path: string) => void }) {
  const { summary } = useServer();
  const { notify } = useToast();
  const [name, setName] = useState("");
  const [image, setImage] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<DemoEnrollment | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!image || !consent) return;
    setBusy(true);
    setError(null);
    try {
      setCreated(await demoEnroll(name, image));
    } catch (caught) {
      setError(readableError(caught));
    } finally {
      setBusy(false);
    }
  }

  async function copyCode() {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.member_code);
      notify("Demo ID copied to the clipboard.");
    } catch {
      notify("Copy failed. Select the ID and copy it manually.", "error");
    }
  }

  if (summary && !summary.demo_mode) {
    return (
      <div className="app-shell">
        <AppHeader navigate={navigate} />
        <main className="page-loader"><Sparkles className="text-mint" size={32} /><p>Self-service demo enrollment is turned off on this server.</p>
          <button type="button" className="button-secondary" onClick={() => navigate("/")}>Back to start</button></main>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <AppHeader navigate={navigate} currentPortal="demo" />
      <main className="demo-page">
        <section className="demo-intro">
          <p className="eyebrow text-mint">Live demo · no account needed</p>
          <h1>Try EtherFace with your own face.</h1>
          <p>Create a temporary demo identity in seconds, then sign in with a live head-turn check. Your template is erased automatically after 24 hours.</p>
          <ul className="demo-steps">
            <li><span>1</span> Pick a display name</li>
            <li><span>2</span> Take one front-facing photo</li>
            <li><span>3</span> Sign in with your new demo ID</li>
          </ul>
          <div className="demo-guarantees">
            <span><Trash2 size={15} /> Auto-erased in 24h</span>
            <span><ShieldCheck size={15} /> Photo discarded after processing</span>
            <span><Clock3 size={15} /> Takes under a minute</span>
          </div>
        </section>

        {created ? (
          <section className="demo-result" aria-live="polite">
            <span className="demo-result-icon"><CheckCircle2 size={30} /></span>
            <p className="eyebrow text-mint">{created.replaced_previous ? "Welcome back" : "You’re enrolled"}</p>
            <h2>Hi {created.display_name.split(" ")[0]}, here is your demo ID</h2>
            <div className="demo-code">
              <code>{created.member_code}</code>
              <button type="button" className="icon-button" onClick={copyCode} aria-label="Copy demo ID"><Copy size={17} /></button>
            </div>
            <p className="muted-copy">
              {created.replaced_previous ? "Your previous demo ID was retired and replaced by this one. " : ""}
              It expires {formatRelative(created.expires_at)}.
            </p>
            <button type="button" className="button-primary w-full justify-center" onClick={() => navigate(`/login?code=${encodeURIComponent(created.member_code)}`)}>
              Sign in with this ID <ArrowRight size={18} />
            </button>
            <button type="button" className="text-action mt-4" onClick={() => { setCreated(null); setImage(null); setConsent(false); }}>
              Start over
            </button>
          </section>
        ) : (
          <form className="demo-form" onSubmit={submit}>
            <label className="field-label">
              <span>Display name</span>
              <span className="input-with-icon">
                <UserRound size={18} />
                <input className="text-input" value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Priya" minLength={2} maxLength={60} required />
              </span>
              <small>Shown on your demo account. No email or other details needed.</small>
            </label>
            <FaceCapture value={image} onChange={setImage} disabled={busy} title="Take a front-facing photo" description="Look straight at the camera with even lighting. Only one face should be visible." />
            <label className="consent-check">
              <input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} required />
              <span>
                <strong>I agree to temporary biometric processing</strong>
                <small>A numerical face template is stored for up to 24 hours so I can try signing in, then erased automatically. The photo itself is never stored.</small>
              </span>
            </label>
            {error && <p className="form-error" role="alert">{error}</p>}
            <button type="submit" className="button-primary w-full justify-center" disabled={busy || !image || !consent || name.trim().length < 2}>
              {busy ? <LoaderCircle className="animate-spin" size={18} /> : <Sparkles size={18} />}
              {busy ? "Creating your demo identity…" : "Create my demo ID"}
            </button>
          </form>
        )}
      </main>
    </div>
  );
}

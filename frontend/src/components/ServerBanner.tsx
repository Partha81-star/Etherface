import { CloudOff, LoaderCircle, RefreshCw } from "lucide-react";
import { useServer } from "../context/ServerContext";

export function ServerBanner() {
  const { state, wakeSeconds } = useServer();
  if (state === "online" || state === "checking") return null;

  if (state === "offline") {
    return (
      <div className="server-banner server-banner-offline" role="alert">
        <CloudOff size={18} />
        <p><strong>The EtherFace server is asleep or not responding.</strong> Reloading the page wakes it; this can take up to a minute.</p>
        {/* Some free hosts only wake a sleeping app on a full page load, not on background requests. */}
        <button type="button" onClick={() => window.location.reload()}><RefreshCw size={15} /> Reload</button>
      </div>
    );
  }

  const progress = Math.min(95, Math.round((wakeSeconds / 60) * 100));
  return (
    <div className="server-banner" role="status" aria-live="polite">
      <LoaderCircle className="animate-spin" size={18} />
      <p>
        <strong>Waking up the secure server…</strong> The free hosting tier sleeps when idle, so the first visit can take up to a minute.
      </p>
      <span className="server-banner-progress" aria-hidden="true"><span style={{ width: `${progress}%` }} /></span>
    </div>
  );
}

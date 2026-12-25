import { CloudOff, LoaderCircle, RefreshCw } from "lucide-react";
import { useServer } from "../context/ServerContext";

export function ServerBanner() {
  const { state, wakeSeconds, retry } = useServer();
  if (state === "online" || state === "checking") return null;

  if (state === "offline") {
    return (
      <div className="server-banner server-banner-offline" role="alert">
        <CloudOff size={18} />
        <p><strong>The EtherFace server is not responding.</strong> It may be redeploying. Try again in a moment.</p>
        <button type="button" onClick={retry}><RefreshCw size={15} /> Retry</button>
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

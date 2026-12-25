import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { getPublicSummary, onServerWake, pingHealth, type PublicSummary } from "../api/client";

export type ServerState = "checking" | "waking" | "online" | "offline";

type ServerContextValue = {
  state: ServerState;
  summary: PublicSummary | null;
  refreshSummary: () => Promise<void>;
  retry: () => void;
  wakeSeconds: number;
};

const ServerContext = createContext<ServerContextValue | null>(null);
const WAKE_LIMIT_SECONDS = 120;

export function ServerProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<ServerState>("checking");
  const [summary, setSummary] = useState<PublicSummary | null>(null);
  const [wakeSeconds, setWakeSeconds] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const pendingWakes = useRef(0);

  const refreshSummary = useCallback(async () => {
    try {
      setSummary(await getPublicSummary());
    } catch {
      /* the banner already reflects connectivity problems */
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const startedAt = Date.now();

    async function probe(first: boolean) {
      const ok = await pingHealth(first ? 3_500 : 6_000);
      if (cancelled) return;
      if (ok) {
        setState("online");
        void refreshSummary();
        return;
      }
      const elapsed = Math.round((Date.now() - startedAt) / 1000);
      setWakeSeconds(elapsed);
      if (elapsed > WAKE_LIMIT_SECONDS) {
        setState("offline");
        return;
      }
      setState("waking");
      timer = window.setTimeout(() => void probe(false), 2_500);
    }

    void probe(true);
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [attempt, refreshSummary]);

  useEffect(() => {
    if (state !== "waking") return;
    const tick = window.setInterval(() => setWakeSeconds((value) => value + 1), 1_000);
    return () => window.clearInterval(tick);
  }, [state]);

  useEffect(() => onServerWake((waking) => {
    pendingWakes.current = Math.max(0, pendingWakes.current + (waking ? 1 : -1));
    setState((current) => {
      if (waking && current === "online") return "waking";
      if (!waking && pendingWakes.current === 0 && current === "waking") return "online";
      return current;
    });
  }), []);

  const retry = useCallback(() => {
    setWakeSeconds(0);
    setState("checking");
    setAttempt((value) => value + 1);
  }, []);

  const value = useMemo(
    () => ({ state, summary, refreshSummary, retry, wakeSeconds }),
    [state, summary, refreshSummary, retry, wakeSeconds],
  );
  return <ServerContext.Provider value={value}>{children}</ServerContext.Provider>;
}

// The hook lives beside its provider on purpose; it is not a component.
// eslint-disable-next-line react-refresh/only-export-components
export function useServer(): ServerContextValue {
  const value = useContext(ServerContext);
  if (!value) throw new Error("useServer must be used inside <ServerProvider>");
  return value;
}

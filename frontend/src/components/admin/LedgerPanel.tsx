import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Anchor, Blocks, CheckCircle2, ExternalLink, Link2, LoaderCircle, RefreshCw, ShieldCheck, ShieldX } from "lucide-react";
import { anchorLedger, getLedger, verifyLedger, type Ledger, type LedgerVerification } from "../../api/client";
import { useToast } from "../../context/ToastContext";
import { readableError } from "../../utils/errors";
import { formatRelative, shortHash } from "../../utils/format";

const EVENT_LABELS: Record<string, string> = {
  "member.enrolled": "Member enrolled",
  "member.activated": "Access restored",
  "member.deactivated": "Access paused",
  "member.face_reenrolled": "Face re-enrolled",
  "member.erased": "Member erased",
  "auth.success": "Sign-in succeeded",
  "auth.failed": "Sign-in failed",
};

const ANCHOR_STATUS: Record<string, { label: string; tone: "good" | "bad" | "muted" }> = {
  verified: { label: "Verified on-chain", tone: "good" },
  mismatch: { label: "Ledger changed after anchoring", tone: "bad" },
  not_found: { label: "Not found on-chain", tone: "bad" },
  ledger_missing: { label: "Ledger record missing", tone: "bad" },
  unavailable: { label: "Chain session unavailable", tone: "muted" },
  unknown: { label: "Not checked yet", tone: "muted" },
};

function describePayload(payload: Ledger["events"][number]["payload"]): string {
  const parts: string[] = [];
  if (payload.member_code) parts.push(String(payload.member_code));
  if (payload.liveness) parts.push(`liveness ${payload.liveness}`);
  if (payload.code) parts.push(String(payload.code).toLowerCase().replace(/_/g, " "));
  if (payload.reason) parts.push(String(payload.reason).replace(/_/g, " "));
  if (payload.source === "demo") parts.push("self-service demo");
  if (payload.template) parts.push(`template ${String(payload.template).slice(0, 8)}…`);
  return parts.join(" · ") || "—";
}

export function LedgerPanel({ token }: { token: string }) {
  const { notify } = useToast();
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [verification, setVerification] = useState<LedgerVerification | null>(null);
  const [loading, setLoading] = useState(true);
  const [anchoring, setAnchoring] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setLedger(await getLedger(token));
    } catch (caught) {
      setError(readableError(caught));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => { void load(); }, [load]);

  async function anchor() {
    setAnchoring(true);
    try {
      const result = await anchorLedger(token);
      notify(`Ledger head #${result.ledger_sequence} anchored in block ${result.block_number}.`);
      setVerification(null);
      await load();
    } catch (caught) {
      notify(readableError(caught), "error");
    } finally {
      setAnchoring(false);
    }
  }

  async function verify() {
    setVerifying(true);
    try {
      const result = await verifyLedger(token);
      setVerification(result);
      notify(result.integrity.valid ? `All ${result.integrity.checked} ledger records verified.` : "Tampering detected in the ledger.", result.integrity.valid ? "success" : "error");
    } catch (caught) {
      notify(readableError(caught), "error");
    } finally {
      setVerifying(false);
    }
  }

  const integrity = verification?.integrity ?? ledger?.integrity;
  const anchorStatus = new Map(verification?.anchors.map((item) => [item.ledger_sequence, item]) ?? []);

  return (
    <section className="admin-section">
      <div className="section-heading">
        <div>
          <p className="eyebrow text-mint">Tamper-evident audit</p>
          <h1>Audit ledger</h1>
          <p>Every enrollment, access change, erasure and sign-in is hash-chained. Anchor the latest hash on the blockchain so history can’t be silently rewritten.</p>
        </div>
        <span className="section-icon"><Blocks size={24} /></span>
      </div>

      {error && <div className="admin-error" role="alert"><AlertTriangle size={18} /><span>{error}</span><button type="button" onClick={() => void load()}>Retry</button></div>}

      {loading && !ledger ? (
        <div className="page-loader compact"><LoaderCircle className="animate-spin text-mint" size={28} /><p>Recomputing the hash chain…</p></div>
      ) : ledger && integrity ? (
        <>
          <div className="ledger-summary">
            <article className={integrity.valid ? "ledger-card good" : "ledger-card bad"}>
              {integrity.valid ? <ShieldCheck size={22} /> : <ShieldX size={22} />}
              <div>
                <p>Chain integrity</p>
                <strong>{integrity.valid ? "Intact" : "Broken"}</strong>
                <small>{integrity.valid ? `${integrity.checked} records recomputed` : `${integrity.reason} (record #${integrity.first_invalid_sequence})`}</small>
              </div>
            </article>
            <article className="ledger-card">
              <Link2 size={22} />
              <div>
                <p>Ledger head</p>
                <strong className="mono">{ledger.head_sequence ? `#${ledger.head_sequence}` : "Empty"}</strong>
                <small className="mono" title={ledger.head_hash ?? undefined}>{shortHash(ledger.head_hash, 8)}</small>
              </div>
            </article>
            <article className="ledger-card">
              <Blocks size={22} />
              <div>
                <p>Blockchain</p>
                <strong>{ledger.chain.connected ? ledger.chain.network : "Unavailable"}</strong>
                <small className="mono" title={ledger.chain.contract_address ?? ledger.chain.detail ?? undefined}>
                  {ledger.chain.connected ? `Contract ${shortHash(ledger.chain.contract_address, 4)}` : ledger.chain.detail}
                </small>
              </div>
            </article>
          </div>

          {ledger.chain.connected && !ledger.chain.persistent && (
            <p className="ledger-note"><AlertTriangle size={15} /> {ledger.chain.mode === "embedded" ? "This server uses an in-memory EVM: anchors are real transactions, but the chain resets when the server restarts. Point RPC_URL at a public testnet for permanent anchors." : "Connected to a local development chain. Anchors disappear when the node restarts."}</p>
          )}

          <div className="ledger-actions">
            <button type="button" className="button-primary" onClick={anchor} disabled={anchoring || !ledger.chain.connected || ledger.unanchored_events === 0 || !integrity.valid}>
              {anchoring ? <LoaderCircle className="animate-spin" size={17} /> : <Anchor size={17} />}
              {anchoring ? "Writing to the chain…" : ledger.unanchored_events ? `Anchor ${ledger.unanchored_events} new event${ledger.unanchored_events === 1 ? "" : "s"}` : "Head already anchored"}
            </button>
            <button type="button" className="button-secondary" onClick={verify} disabled={verifying}>
              {verifying ? <LoaderCircle className="animate-spin" size={16} /> : <ShieldCheck size={16} />} Verify ledger &amp; anchors
            </button>
            <button type="button" className="button-secondary" onClick={() => void load()} disabled={loading}><RefreshCw size={15} /> Refresh</button>
          </div>

          <div className="ledger-grid">
            <article className="activity-panel">
              <div className="card-heading"><div><p className="eyebrow">Hash chain</p><h2>Latest events</h2></div><span className="muted-copy small">{ledger.total_events} total</span></div>
              {ledger.events.length ? (
                <ol className="ledger-events">
                  {ledger.events.map((event) => {
                    const broken = integrity.first_invalid_sequence != null && event.sequence >= integrity.first_invalid_sequence;
                    return (
                      <li key={event.sequence} className={broken ? "broken" : undefined}>
                        <span className="ledger-seq mono">#{event.sequence}</span>
                        <div>
                          <strong>{EVENT_LABELS[event.event_type] ?? event.event_type}</strong>
                          <small>{describePayload(event.payload)}</small>
                          <code title={`hash ${event.event_hash}\nprev ${event.prev_hash}`}>{shortHash(event.event_hash, 6)}</code>
                        </div>
                        <div className="ledger-meta">
                          {event.anchored ? <span className="anchor-chip"><Anchor size={12} /> anchored</span> : <span className="anchor-chip pending">pending</span>}
                          <time dateTime={event.created_at}>{formatRelative(event.created_at)}</time>
                        </div>
                      </li>
                    );
                  })}
                </ol>
              ) : (
                <div className="activity-empty"><Blocks size={27} /><strong>No ledger events yet</strong><p>Enroll a member or sign in to create the first record.</p></div>
              )}
            </article>

            <article className="activity-panel">
              <div className="card-heading"><div><p className="eyebrow">On-chain</p><h2>Anchors</h2></div></div>
              {ledger.anchors.length ? (
                <ol className="anchor-list">
                  {ledger.anchors.map((item) => {
                    const checked = anchorStatus.get(item.ledger_sequence);
                    const status = ANCHOR_STATUS[checked?.status ?? "unknown"] ?? ANCHOR_STATUS.unknown;
                    return (
                      <li key={item.tx_hash}>
                        <div className="anchor-head">
                          <strong>Head #{item.ledger_sequence}</strong>
                          <span className={`anchor-status ${status.tone}`}>
                            {status.tone === "good" ? <CheckCircle2 size={13} /> : status.tone === "bad" ? <ShieldX size={13} /> : null}
                            {status.label}
                          </span>
                        </div>
                        <dl>
                          <div><dt>Block</dt><dd className="mono">{item.block_number.toLocaleString()}</dd></div>
                          <div><dt>Network</dt><dd>{item.network}</dd></div>
                          <div><dt>Tx</dt><dd className="mono" title={item.tx_hash}>
                            {item.explorer_url ? <a href={item.explorer_url} target="_blank" rel="noreferrer">{shortHash(item.tx_hash, 5)} <ExternalLink size={11} /></a> : shortHash(item.tx_hash, 5)}
                          </dd></div>
                          <div><dt>When</dt><dd>{formatRelative(item.anchored_at)}</dd></div>
                        </dl>
                        {checked && checked.status !== "verified" && <p className="anchor-detail">{checked.detail}</p>}
                      </li>
                    );
                  })}
                </ol>
              ) : (
                <div className="activity-empty"><Anchor size={27} /><strong>Nothing anchored yet</strong><p>Anchor the ledger head to seal the audit trail on-chain.</p></div>
              )}
            </article>
          </div>
        </>
      ) : null}
    </section>
  );
}

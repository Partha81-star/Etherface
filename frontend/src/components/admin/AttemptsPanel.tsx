import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, CheckCircle2, Download, LoaderCircle, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import { listAttempts, type AuthenticationAttempt } from "../../api/client";
import { readableError } from "../../utils/errors";
import { describeFailure, formatRelative } from "../../utils/format";

type Filter = "all" | "success" | "failed";

function livenessLabel(value: AuthenticationAttempt["liveness"]): string {
  if (value === "passed") return "Head turn verified";
  if (value === "failed") return "Failed";
  if (value === "skipped") return "Still photo";
  return "—";
}

function toCsv(rows: AuthenticationAttempt[]): string {
  const header = ["attempted_at", "status", "member_code", "member_name", "failure_code", "liveness", "match_score"];
  const escape = (value: unknown) => {
    const text = value == null ? "" : String(value);
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  return [header.join(","), ...rows.map((row) => header.map((key) => escape(row[key as keyof AuthenticationAttempt])).join(","))].join("\n");
}

export function AttemptsPanel({ token }: { token: string }) {
  const [attempts, setAttempts] = useState<AuthenticationAttempt[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setAttempts(await listAttempts(token, 200));
    } catch (caught) {
      setError(readableError(caught));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => { void load(); }, [load]);

  const visible = useMemo(() => attempts.filter((item) => filter === "all" || item.status === filter), [attempts, filter]);

  function exportCsv() {
    const blob = new Blob([toCsv(visible)], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `etherface-attempts-${new Date().toISOString().slice(0, 10)}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="admin-section">
      <div className="section-heading">
        <div><p className="eyebrow text-mint">Security monitoring</p><h1>Authentication activity</h1><p>Every sign-in attempt with its outcome, failure reason, liveness result and similarity score.</p></div>
        <span className="section-icon"><Activity size={24} /></span>
      </div>
      <div className="directory-toolbar">
        <div className="filter-tabs" role="group" aria-label="Outcome filter">
          {(["all", "success", "failed"] as const).map((item) => (
            <button type="button" key={item} className={filter === item ? "active" : ""} aria-pressed={filter === item} onClick={() => setFilter(item)}>
              {item === "all" ? "All" : item === "success" ? "Successful" : "Failed"}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <button type="button" className="button-secondary" onClick={exportCsv} disabled={!visible.length}><Download size={15} /> Export CSV</button>
          <button type="button" className="button-secondary" onClick={() => void load()} disabled={loading}><RefreshCw size={15} /> Refresh</button>
        </div>
      </div>
      {error && <p className="form-error mb-4" role="alert">{error}</p>}
      <div className="directory-panel">
        {loading && !attempts.length ? (
          <div className="directory-empty"><LoaderCircle className="animate-spin text-mint" size={26} /><p>Loading activity…</p></div>
        ) : !visible.length ? (
          <div className="directory-empty"><Activity size={30} /><strong>No attempts in this view</strong><p>Member sign-in attempts will appear here.</p></div>
        ) : (
          <div className="member-table-wrap always">
            <table className="member-table">
              <thead><tr><th>Outcome</th><th>Member</th><th>Reason</th><th>Liveness</th><th>Similarity</th><th>When</th></tr></thead>
              <tbody>
                {visible.map((attempt) => (
                  <tr key={attempt.id}>
                    <td>
                      <span className={attempt.status === "success" ? "outcome success" : "outcome failed"}>
                        {attempt.status === "success" ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
                        {attempt.status === "success" ? "Success" : "Failed"}
                      </span>
                    </td>
                    <td>{attempt.member_code ? <><strong className="cell-strong">{attempt.member_name}</strong><small className="cell-sub">{attempt.member_code}</small></> : <span className="cell-sub">Unknown or erased ID</span>}</td>
                    <td>{attempt.status === "success" ? "—" : describeFailure(attempt.failure_code)}</td>
                    <td>{attempt.liveness === "passed" ? <span className="liveness-chip"><ShieldCheck size={12} /> {livenessLabel(attempt.liveness)}</span> : livenessLabel(attempt.liveness)}</td>
                    <td className="num">{attempt.match_score != null ? `${Math.round(attempt.match_score * 100)}%` : "—"}</td>
                    <td title={new Date(attempt.attempted_at).toLocaleString()}>{formatRelative(attempt.attempted_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <p className="directory-count">Showing {visible.length} of the latest {attempts.length} attempts</p>
    </section>
  );
}

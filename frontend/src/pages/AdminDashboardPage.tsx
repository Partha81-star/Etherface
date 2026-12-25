import { useCallback, useEffect, useState } from "react";
import { Activity, AlertTriangle, ArrowRight, Blocks, CheckCircle2, Fingerprint, LayoutDashboard, LoaderCircle, ScanFace, ShieldCheck, UserPlus, UsersRound, XCircle } from "lucide-react";
import {
  ApiError,
  deleteMember,
  getAdminOverview,
  getAdminProfile,
  getSystemStatus,
  listMembers,
  setMemberStatus,
  type AdminOverview,
  type AdminProfile,
  type Member,
  type SystemStatus,
} from "../api/client";
import { AppHeader } from "../components/AppHeader";
import { ActivityChart } from "../components/admin/ActivityChart";
import { AttemptsPanel } from "../components/admin/AttemptsPanel";
import { EraseMemberDialog, ReenrollDialog } from "../components/admin/Dialogs";
import { LedgerPanel } from "../components/admin/LedgerPanel";
import { MemberDirectory } from "../components/admin/MemberDirectory";
import { MemberEnrollmentForm } from "../components/admin/MemberEnrollmentForm";
import { useToast } from "../context/ToastContext";
import { readableError } from "../utils/errors";
import { describeFailure, formatRelative } from "../utils/format";

type View = "overview" | "members" | "enroll" | "activity" | "ledger";

type Props = {
  token: string;
  navigate: (path: string) => void;
  onLogout: () => void;
};

const VIEWS: { key: View; label: string; icon: typeof LayoutDashboard }[] = [
  { key: "overview", label: "Overview", icon: LayoutDashboard },
  { key: "members", label: "Members", icon: UsersRound },
  { key: "enroll", label: "Register member", icon: UserPlus },
  { key: "activity", label: "Activity", icon: Activity },
  { key: "ledger", label: "Audit ledger", icon: Blocks },
];

function initialView(): View {
  const hash = window.location.hash.replace("#", "") as View;
  return VIEWS.some((item) => item.key === hash) ? hash : "overview";
}

export function AdminDashboardPage({ token, navigate, onLogout }: Props) {
  const { notify } = useToast();
  const [view, setViewState] = useState<View>(initialView);
  const [profile, setProfile] = useState<AdminProfile | null>(null);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reenrolling, setReenrolling] = useState<Member | null>(null);
  const [erasing, setErasing] = useState<Member | null>(null);

  const setView = useCallback((next: View) => {
    setViewState(next);
    window.history.replaceState({}, "", `/admin/dashboard${next === "overview" ? "" : `#${next}`}`);
  }, []);

  const handleError = useCallback((caught: unknown) => {
    if (caught instanceof ApiError && caught.status === 401) {
      onLogout();
      return;
    }
    setError(readableError(caught));
  }, [onLogout]);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextProfile, nextOverview, nextMembers] = await Promise.all([
        getAdminProfile(token),
        getAdminOverview(token),
        listMembers(token),
      ]);
      setProfile(nextProfile);
      setOverview(nextOverview);
      setMembers(nextMembers.items);
    } catch (caught) {
      handleError(caught);
    } finally {
      setLoading(false);
    }
    getSystemStatus().then(setSystem).catch(() => setSystem(null));
  }, [token, handleError]);

  useEffect(() => { void refresh(); }, [refresh]);

  const refreshOverview = useCallback(() => {
    void getAdminOverview(token).then(setOverview).catch(handleError);
  }, [token, handleError]);

  async function toggleMember(member: Member) {
    try {
      const updated = await setMemberStatus(token, member.id, !member.is_active);
      setMembers((items) => items.map((item) => item.id === updated.id ? updated : item));
      notify(updated.is_active ? `${updated.full_name} can sign in again.` : `${updated.full_name} was deactivated and signed out.`);
      refreshOverview();
    } catch (caught) {
      notify(readableError(caught), "error");
    }
  }

  function memberEnrolled(member: Member) {
    setMembers((items) => [member, ...items]);
    refreshOverview();
  }

  function memberUpdated(member: Member) {
    setMembers((items) => items.map((item) => item.id === member.id ? member : item));
    setReenrolling(null);
    notify(`New face template saved for ${member.full_name}.`);
    refreshOverview();
  }

  async function eraseMember(member: Member) {
    const result = await deleteMember(token, member.id);
    setMembers((items) => items.filter((item) => item.id !== member.id));
    setErasing(null);
    notify(result.detail);
    refreshOverview();
  }

  const successRate = overview && overview.authentications_today
    ? Math.round((overview.successful_today / overview.authentications_today) * 100)
    : null;

  return (
    <div className="app-shell">
      <AppHeader navigate={navigate} currentPortal="admin" identity={profile?.name || "Administrator"} onLogout={onLogout} />
      <div className="admin-layout">
        <aside className="admin-sidebar">
          <div className="admin-sidebar-label"><ShieldCheck size={18} /><span>Admin console</span></div>
          <nav aria-label="Admin sections">
            {VIEWS.map(({ key, label, icon: Icon }) => (
              <button type="button" key={key} className={view === key ? "active" : ""} aria-current={view === key ? "page" : undefined} onClick={() => setView(key)}>
                <Icon size={18} /> {label}
                {key === "members" && <span>{members.length}</span>}
              </button>
            ))}
          </nav>
          <div className="admin-sidebar-foot">
            <Fingerprint size={18} />
            <p>
              <strong>{system ? system.face_backend : "Face engine"}</strong>
              <span>{system ? `${system.database === "postgresql" ? "PostgreSQL" : "SQLite"} · ${system.chain.connected ? system.chain.network : "chain offline"} · v${system.version}` : "Templates never leave the server."}</span>
            </p>
          </div>
        </aside>

        <main className="admin-main">
          {error && <div className="admin-error" role="alert"><XCircle size={18} /><span>{error}</span><button type="button" onClick={() => setError(null)}>Dismiss</button></div>}
          {loading && !overview && view !== "ledger" && view !== "activity" ? (
            <div className="page-loader"><LoaderCircle className="animate-spin text-mint" size={32} /><p>Loading the admin console…</p></div>
          ) : view === "enroll" ? (
            <MemberEnrollmentForm token={token} onEnrolled={memberEnrolled} />
          ) : view === "members" ? (
            <MemberDirectory members={members} loading={loading} onToggle={toggleMember} onReenroll={setReenrolling} onErase={setErasing} />
          ) : view === "activity" ? (
            <AttemptsPanel token={token} />
          ) : view === "ledger" ? (
            <LedgerPanel token={token} />
          ) : (
            <section className="admin-section">
              <div className="section-heading overview-heading">
                <div><p className="eyebrow text-mint">Today’s access</p><h1>Good to see you, {profile?.name.split(" ")[0] || "Admin"}.</h1><p>Enrollment, authentication and liveness activity across this installation.</p></div>
                <button type="button" className="button-primary" onClick={() => setView("enroll")}><UserPlus size={17} /> Register member</button>
              </div>

              {overview && overview.needs_reenrollment > 0 && (
                <button type="button" className="attention-banner" onClick={() => setView("members")}>
                  <AlertTriangle size={18} />
                  <span><strong>{overview.needs_reenrollment} member{overview.needs_reenrollment === 1 ? "" : "s"} need a fresh face capture.</strong> Their templates were made with a different face model, so they can’t sign in yet.</span>
                  <ArrowRight size={17} />
                </button>
              )}

              <div className="stat-grid four">
                <article><span className="stat-icon mint"><UsersRound size={19} /></span><p>Active members</p><strong>{overview?.active_members ?? 0}</strong><small>{overview?.total_members ?? 0} enrolled{overview?.demo_members ? ` · ${overview.demo_members} demo` : ""}</small></article>
                <article><span className="stat-icon cyan"><Activity size={19} /></span><p>Attempts today</p><strong>{overview?.authentications_today ?? 0}</strong><small>{successRate == null ? "no attempts yet" : `${successRate}% success rate`}</small></article>
                <article><span className="stat-icon green"><CheckCircle2 size={19} /></span><p>Successful today</p><strong>{overview?.successful_today ?? 0}</strong><small>verified face logins</small></article>
                <article><span className="stat-icon violet"><ScanFace size={19} /></span><p>Liveness verified</p><strong>{overview?.liveness_verified_today ?? 0}</strong><small>head-turn checks passed today</small></article>
              </div>

              <div className="overview-grid">
                <article className="activity-panel chart-panel">
                  <div className="card-heading"><div><p className="eyebrow">Last 7 days</p><h2>Authentication volume</h2></div><button type="button" onClick={() => void refresh()}>Refresh</button></div>
                  {overview && <ActivityChart data={overview.daily_activity} />}
                </article>

                <article className="activity-panel">
                  <div className="card-heading"><div><p className="eyebrow">Audit activity</p><h2>Recent attempts</h2></div><button type="button" onClick={() => setView("activity")}>View all</button></div>
                  {overview?.recent_attempts.length ? (
                    <ol className="activity-list">
                      {overview.recent_attempts.map((attempt) => (
                        <li key={attempt.id}>
                          <span className={attempt.status === "success" ? "activity-icon success" : "activity-icon failed"}>{attempt.status === "success" ? <CheckCircle2 size={17} /> : <XCircle size={17} />}</span>
                          <div>
                            <strong>{attempt.status === "success" ? attempt.member_name : describeFailure(attempt.failure_code)}</strong>
                            <small>
                              {attempt.member_code ?? "Unknown member ID"}
                              {attempt.liveness === "passed" ? " · liveness ✓" : ""}
                            </small>
                          </div>
                          <time dateTime={attempt.attempted_at} title={new Date(attempt.attempted_at).toLocaleString()}>{formatRelative(attempt.attempted_at)}</time>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <div className="activity-empty"><Activity size={27} /><strong>No authentication attempts yet</strong><p>Member login results will appear here.</p></div>
                  )}
                </article>
              </div>

              <div className="quick-grid">
                <article className="quick-panel">
                  <p className="eyebrow">Enrollment flow</p><h2>Ready for a new member?</h2><p>Create the member identity, confirm consent, and capture one face sample. They can sign in immediately with the assigned ID.</p>
                  <button type="button" className="text-action" onClick={() => setView("enroll")}>Start registration <ArrowRight size={17} /></button>
                </article>
                <article className="quick-panel">
                  <p className="eyebrow">Blockchain</p><h2>Seal today’s audit trail</h2><p>Anchor the latest ledger hash on {system?.chain.connected ? system.chain.network : "the chain"} so the history can be proven unmodified later.</p>
                  <button type="button" className="text-action" onClick={() => setView("ledger")}>Open audit ledger <ArrowRight size={17} /></button>
                </article>
              </div>
            </section>
          )}
        </main>
      </div>

      {reenrolling && <ReenrollDialog token={token} member={reenrolling} onClose={() => setReenrolling(null)} onUpdated={memberUpdated} />}
      {erasing && <EraseMemberDialog member={erasing} onCancel={() => setErasing(null)} onConfirm={() => eraseMember(erasing)} />}
    </div>
  );
}

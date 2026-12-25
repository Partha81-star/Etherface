import { useEffect, useState } from "react";
import { BadgeCheck, Building2, CalendarClock, Check, CheckCircle2, Clock3, Fingerprint, LoaderCircle, Mail, ShieldAlert, ShieldCheck, Sparkles, XCircle } from "lucide-react";
import { getCurrentMember, getMemberActivity, type AuthenticationAttempt, type CurrentMember } from "../api/client";
import { AppHeader } from "../components/AppHeader";
import { describeFailure, formatRelative } from "../utils/format";
import { readAuthResult, type StoredAuthResult } from "../utils/session";

type Props = {
  token: string;
  navigate: (path: string) => void;
  onLogout: () => void;
};

export function UserAccountPage({ token, navigate, onLogout }: Props) {
  const [account, setAccount] = useState<CurrentMember | null>(null);
  const [activity, setActivity] = useState<AuthenticationAttempt[]>([]);
  const [invalid, setInvalid] = useState(false);
  const [result] = useState<StoredAuthResult | null>(readAuthResult);

  useEffect(() => {
    getCurrentMember(token).then(setAccount).catch(() => setInvalid(true));
    getMemberActivity(token).then((data) => setActivity(data.items)).catch(() => setActivity([]));
  }, [token]);

  useEffect(() => {
    if (invalid) onLogout();
  }, [invalid, onLogout]);

  if (!account) {
    return (
      <div className="app-shell">
        <AppHeader navigate={navigate} currentPortal="user" />
        <main className="page-loader"><LoaderCircle className="animate-spin text-mint" size={32} /><p>Opening your account…</p></main>
      </div>
    );
  }

  const { member } = account;
  const firstName = member.full_name.split(" ")[0];
  const high = result?.assurance === "high";
  return (
    <div className="app-shell">
      <AppHeader navigate={navigate} currentPortal="user" identity={member.full_name} onLogout={onLogout} />
      <main className="account-page">
        <section className="success-hero">
          <div className="success-seal" aria-hidden="true"><span><Check size={32} /></span></div>
          <p className="eyebrow text-mint">Identity confirmed</p>
          <h1>Welcome, {firstName}.</h1>
          <p>Your face matched the active enrollment for <strong>{member.member_code}</strong>. You are now signed in.</p>
          <div className="success-badges">
            <span className={high ? "assurance-pill high" : "assurance-pill"}>
              {high ? <ShieldCheck size={16} /> : <ShieldAlert size={16} />}
              {high ? "High assurance · liveness verified" : "Standard assurance · still photo"}
            </span>
            {result && (
              <span className="assurance-pill neutral">
                <Fingerprint size={16} /> Similarity {Math.round(result.match_score * 100)}% (threshold {Math.round(result.match_threshold * 100)}%)
              </span>
            )}
          </div>
        </section>

        {member.is_demo && member.expires_at && (
          <div className="demo-expiry" role="note">
            <Sparkles size={18} />
            <p><strong>This is a temporary demo identity.</strong> It and its face template are erased automatically {formatRelative(member.expires_at)}.</p>
          </div>
        )}

        <section className="account-grid">
          <article className="account-card account-card-profile">
            <div className="member-avatar"><Fingerprint size={28} /></div>
            <div><p className="eyebrow">Member profile</p><h2>{member.full_name}</h2><span className="active-pill"><span /> Active member</span></div>
            <dl className="profile-list">
              <div><dt><BadgeCheck size={16} /> Member ID</dt><dd>{member.member_code}</dd></div>
              {!member.is_demo && <div><dt><Mail size={16} /> Email</dt><dd>{member.email}</dd></div>}
              <div><dt><Building2 size={16} /> Department</dt><dd>{member.department || "Not specified"}</dd></div>
            </dl>
          </article>

          <article className="account-card">
            <p className="eyebrow">Session details</p>
            <h2>Access granted</h2>
            <div className="session-metric"><strong>{member.successful_auth_count}</strong><span>successful sign-ins</span></div>
            <div className="session-expiry"><CalendarClock size={18} /><div><span>Session expires</span><strong>{new Date(account.session_expires_at).toLocaleString()}</strong></div></div>
            <button type="button" className="button-secondary w-full justify-center" onClick={onLogout}>Sign out securely</button>
          </article>
        </section>

        <section className="account-card account-activity">
          <div className="card-heading-inline">
            <div><p className="eyebrow">Security activity</p><h2>Recent sign-in attempts</h2></div>
            <Clock3 size={20} />
          </div>
          {activity.length ? (
            <ol className="activity-list compact">
              {activity.map((attempt) => (
                <li key={attempt.id}>
                  <span className={attempt.status === "success" ? "activity-icon success" : "activity-icon failed"}>
                    {attempt.status === "success" ? <CheckCircle2 size={17} /> : <XCircle size={17} />}
                  </span>
                  <div>
                    <strong>{attempt.status === "success" ? "Signed in" : describeFailure(attempt.failure_code)}</strong>
                    <small>
                      {attempt.liveness === "passed" ? "Live head-turn verified" : attempt.liveness === "failed" ? "Live check failed" : "Still photo"}
                      {attempt.match_score != null ? ` · similarity ${Math.round(attempt.match_score * 100)}%` : ""}
                    </small>
                  </div>
                  <time dateTime={attempt.attempted_at}>{formatRelative(attempt.attempted_at)}</time>
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted-copy">No previous attempts recorded.</p>
          )}
          <p className="muted-copy small">Don’t recognize a failed attempt? Tell your administrator. Failed scans never reveal whether a member ID exists.</p>
        </section>
      </main>
    </div>
  );
}

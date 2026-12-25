import { useMemo, useState } from "react";
import { AlertTriangle, Power, RefreshCw, Search, ShieldOff, Sparkles, Trash2, UsersRound } from "lucide-react";
import type { Member } from "../../api/client";
import { formatRelative } from "../../utils/format";

type Props = {
  members: Member[];
  loading: boolean;
  onToggle: (member: Member) => Promise<void>;
  onReenroll: (member: Member) => void;
  onErase: (member: Member) => void;
};

type Filter = "all" | "active" | "inactive" | "demo" | "attention";

const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "active", label: "Active" },
  { key: "inactive", label: "Inactive" },
  { key: "demo", label: "Demo" },
  { key: "attention", label: "Needs attention" },
];

function initials(name: string): string {
  return name.split(" ").filter(Boolean).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
}

function MemberBadges({ member }: { member: Member }) {
  return (
    <>
      {member.is_demo && <span className="member-tag demo"><Sparkles size={11} /> Demo{member.expires_at ? ` · expires ${formatRelative(member.expires_at)}` : ""}</span>}
      {member.needs_reenrollment && <span className="member-tag warn"><AlertTriangle size={11} /> Re-enroll face</span>}
    </>
  );
}

export function MemberDirectory({ members, loading, onToggle, onReenroll, onErase }: Props) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [updating, setUpdating] = useState<number | null>(null);

  const visible = useMemo(() => {
    const term = search.trim().toLowerCase();
    return members.filter((member) => {
      const statusMatch =
        filter === "all" ||
        (filter === "active" && member.is_active) ||
        (filter === "inactive" && !member.is_active) ||
        (filter === "demo" && member.is_demo) ||
        (filter === "attention" && member.needs_reenrollment);
      const textMatch = !term || [member.member_code, member.full_name, member.email, member.department || ""].some((value) => value.toLowerCase().includes(term));
      return statusMatch && textMatch;
    });
  }, [members, search, filter]);

  async function toggle(member: Member) {
    setUpdating(member.id);
    try { await onToggle(member); } finally { setUpdating(null); }
  }

  const actions = (member: Member, mobile = false) => (
    <div className={mobile ? "member-actions mobile" : "member-actions"}>
      <button type="button" className="table-action" disabled={updating === member.id} onClick={() => toggle(member)} title={member.is_active ? "Pause access and revoke sessions" : "Restore access"}>
        {member.is_active ? <ShieldOff size={14} /> : <Power size={14} />}
        {updating === member.id ? "Updating…" : member.is_active ? "Deactivate" : "Reactivate"}
      </button>
      <button type="button" className={member.needs_reenrollment ? "table-action attention" : "table-action"} onClick={() => onReenroll(member)} title="Replace the face template">
        <RefreshCw size={14} /> Re-enroll
      </button>
      <button type="button" className="table-action danger" onClick={() => onErase(member)} aria-label={`Erase ${member.full_name}`} title="Erase member and template">
        <Trash2 size={14} />{mobile ? " Erase" : ""}
      </button>
    </div>
  );

  return (
    <section className="admin-section">
      <div className="section-heading">
        <div><p className="eyebrow text-mint">Access directory</p><h1>Registered members</h1><p>Search identities, review activity, pause or restore access, refresh face templates, or erase a member entirely.</p></div>
        <span className="section-icon"><UsersRound size={24} /></span>
      </div>
      <div className="directory-toolbar">
        <label className="directory-search"><Search size={18} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search name, ID, email, or department" aria-label="Search members" /></label>
        <div className="filter-tabs" role="group" aria-label="Member filter">
          {FILTERS.map((item) => (
            <button type="button" key={item.key} className={filter === item.key ? "active" : ""} aria-pressed={filter === item.key} onClick={() => setFilter(item.key)}>{item.label}</button>
          ))}
        </div>
      </div>

      <div className="directory-panel">
        {loading && !members.length ? (
          <div className="directory-empty"><span className="skeleton-line" /><span className="skeleton-line short" /><p>Loading member directory…</p></div>
        ) : visible.length === 0 ? (
          <div className="directory-empty"><UsersRound size={30} /><strong>{members.length ? "No members match this view" : "No members enrolled yet"}</strong><p>{members.length ? "Try a different search or filter." : "Use Register member to add the first person."}</p></div>
        ) : (
          <>
            <div className="member-table-wrap">
              <table className="member-table">
                <thead><tr><th>Member</th><th>Department</th><th>Enrolled</th><th>Last sign-in</th><th>Sign-ins</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {visible.map((member) => (
                    <tr key={member.id}>
                      <td>
                        <div className="member-cell">
                          <span>{initials(member.full_name)}</span>
                          <div><strong>{member.full_name}</strong><small>{member.member_code}{member.is_demo ? "" : ` · ${member.email}`}</small><div className="member-tags"><MemberBadges member={member} /></div></div>
                        </div>
                      </td>
                      <td>{member.department || "—"}</td>
                      <td>{new Date(member.enrolled_at).toLocaleDateString()}</td>
                      <td>{member.last_authenticated_at ? formatRelative(member.last_authenticated_at) : "Never"}</td>
                      <td className="num">{member.successful_auth_count}</td>
                      <td><span className={member.is_active ? "member-status active" : "member-status inactive"}><i />{member.is_active ? "Active" : "Inactive"}</span></td>
                      <td>{actions(member)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="member-card-list">
              {visible.map((member) => (
                <article className="member-mobile-card" key={member.id}>
                  <div className="member-cell"><span>{initials(member.full_name)}</span><div><strong>{member.full_name}</strong><small>{member.member_code}</small></div></div>
                  <span className={member.is_active ? "member-status active" : "member-status inactive"}><i />{member.is_active ? "Active" : "Inactive"}</span>
                  <div className="member-tags"><MemberBadges member={member} /></div>
                  <dl><div><dt>Email</dt><dd>{member.is_demo ? "—" : member.email}</dd></div><div><dt>Department</dt><dd>{member.department || "—"}</dd></div><div><dt>Sign-ins</dt><dd>{member.successful_auth_count}</dd></div></dl>
                  {actions(member, true)}
                </article>
              ))}
            </div>
          </>
        )}
      </div>
      <p className="directory-count">Showing {visible.length} of {members.length} registered members</p>
    </section>
  );
}

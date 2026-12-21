import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../ctx.js";
import { Empty, Msg } from "../ui.jsx";

function CredentialsNotice({ credentials, onDismiss }) {
  if (!credentials.length) return null;
  return (
    <section className="panel credentials-notice">
      <h3>New login credentials</h3>
      <p className="hint">These passwords are shown only once. Share each login ID and password directly with its member.</p>
      <div className="scroll">
        <table>
          <thead><tr><th>Member</th><th>Login ID</th><th>Temporary password</th></tr></thead>
          <tbody>{credentials.map((credential) => (
            <tr key={`${credential.login_id}-${credential.member_id || "user"}`}>
              <td>{credential.name}</td>
              <td><code>{credential.login_id}</code></td>
              <td><code>{credential.password}</code></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <button type="button" className="link" onClick={onDismiss}>Dismiss credentials</button>
    </section>
  );
}

export default function Members() {
  const { user, loadInfo } = useApp();
  const [list, setList] = useState([]);
  const [f, setF] = useState({ name: "", phone: "" });
  const [msg, setMsg] = useState("");
  const [credentials, setCredentials] = useState([]);
  const [managerId, setManagerId] = useState("");
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [editF, setEditF] = useState({ name: "", phone: "" });
  const canEdit = user.is_admin || user.is_manager;

  const loadMembers = async () => {
    const members = await api("/members");
    setList(members);
  };

  useEffect(() => {
    let cancelled = false;
    const initialize = async () => {
      try {
        if (canEdit) {
          const provisioned = await api("/admin/provision-missing", { method: "POST" });
          if (!cancelled) setCredentials(provisioned.credentials);
        }
        const members = await api("/members");
        if (!cancelled) setList(members);
        if (user.is_admin) {
          const manager = await api("/admin/manager");
          if (!cancelled) setManagerId(manager.member_id ? String(manager.member_id) : "");
        }
      } catch (error) {
        if (!cancelled) setMsg(error.message);
      }
    };
    initialize();
    return () => { cancelled = true; };
  }, [canEdit, user.is_admin]);

  const add = async (event) => {
    event.preventDefault();
    setSaving(true);
    try {
      const result = await api("/members", { method: "POST", body: f });
      setF({ name: "", phone: "" });
      setCredentials([result.credentials]);
      setMsg("");
      await loadMembers();
    } catch (error) {
      setMsg(error.message);
    } finally {
      setSaving(false);
    }
  };

  const remove = async (member) => {
    if (!confirm(`Remove ${member.name}? Their past deposits and meals stay in earlier reports.`)) return;
    try {
      await api(`/members/${member.id}`, { method: "DELETE" });
      setMsg("");
      await loadMembers();
    } catch (error) {
      setMsg(error.message);
    }
  };

  const resetPassword = async (member) => {
    setSaving(true);
    try {
      const result = await api(`/members/${member.id}/reset-password`, { method: "POST" });
      setCredentials([result.credentials]);
      setMsg("");
    } catch (error) {
      setMsg(error.message);
    } finally {
      setSaving(false);
    }
  };

  const startEdit = (member) => {
    setEditingId(member.id);
    setEditF({ name: member.name, phone: member.phone || "" });
    setMsg("");
  };

  const saveEdit = async (member) => {
    setSaving(true);
    try {
      await api(`/members/${member.id}`, { method: "PATCH", body: editF });
      setEditingId(null);
      setMsg("");
      await loadMembers();
    } catch (error) {
      setMsg(error.message);
    } finally {
      setSaving(false);
    }
  };

  const assignManager = async (event) => {
    event.preventDefault();
    setSaving(true);
    try {
      await api("/admin/manager", {
        method: "PUT",
        body: { member_id: managerId ? Number(managerId) : null },
      });
      setMsg("App manager updated.");
      await Promise.all([loadMembers(), loadInfo()]);
    } catch (error) {
      setMsg(error.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <h2>Members &amp; logins <small>{list.length} active</small></h2>
      {!canEdit && <p className="hint">View-only. The administrator or designated app manager can manage member accounts.</p>}
      <Msg text={msg} />
      <CredentialsNotice credentials={credentials} onDismiss={() => setCredentials([])} />

      {user.is_admin && <form className="panel row manager-assignment" onSubmit={assignManager}>
        <div>
          <h3>Designated app manager</h3>
          <p className="hint">The manager can manage app data across all months. Only the admin can change this assignment or reset all app data.</p>
        </div>
        <label>Manager
          <select value={managerId} onChange={(event) => setManagerId(event.target.value)}>
            <option value="">No manager</option>
            {list.filter((member) => member.has_account && member.account_active).map((member) => (
              <option key={member.id} value={member.id}>{member.name} ({member.login_id})</option>
            ))}
          </select>
        </label>
        <button className="primary" disabled={saving}>Save manager</button>
      </form>}

      {canEdit && <form className="panel row" onSubmit={add}>
        <label>Name<input required value={f.name} onChange={(event) => setF({ ...f, name: event.target.value })} /></label>
        <label>Phone<input value={f.phone} onChange={(event) => setF({ ...f, phone: event.target.value })} /></label>
        <button className="primary" disabled={saving}>{saving ? "Adding…" : "Add member & generate login"}</button>
      </form>}

      <section className="panel">
        {list.length === 0 ? <Empty>{canEdit ? "No members yet. Add the first one above." : "No members have been added yet."}</Empty> : (
          <div className="scroll">
            <table><thead><tr><th>Name</th><th>Phone</th><th>Joined</th><th>Login ID</th><th>Role</th>{canEdit && <th />}</tr></thead>
              <tbody>{list.map((member) => (
                <tr key={member.id}>
                  <td>{editingId === member.id
                    ? <input aria-label={`Name for ${member.name}`} value={editF.name} onChange={(event) => setEditF({ ...editF, name: event.target.value })} />
                    : member.name}</td>
                  <td>{editingId === member.id
                    ? <input aria-label={`Phone for ${member.name}`} value={editF.phone} onChange={(event) => setEditF({ ...editF, phone: event.target.value })} />
                    : member.phone || "–"}</td>
                  <td>{member.joined}</td>
                  <td>{member.account_active ? <code>{member.login_id}</code> : member.has_account ? "Login disabled" : "No login"}</td>
                  <td>{member.is_global_manager ? "App manager" : "Member"}</td>
                  {canEdit && <td className="r member-actions">
                    {editingId === member.id ? <>
                      <button type="button" className="link" disabled={saving} onClick={() => saveEdit(member)}>Save</button>
                      <button type="button" className="link" disabled={saving} onClick={() => setEditingId(null)}>Cancel</button>
                    </> : <button type="button" className="link" disabled={saving} onClick={() => startEdit(member)}>Edit</button>}
                    {member.account_active && <button type="button" className="member-reset-btn" aria-label={`Reset password for ${member.name}`} title="Generate a new temporary password" disabled={saving} onClick={() => resetPassword(member)}>
                      <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                        <circle cx="7.5" cy="15.5" r="5.5" />
                        <path d="m21 2-9.6 9.6M15.5 7.5l3 3L22 7l-3-3" />
                      </svg>
                      <span>Reset password</span>
                    </button>}
                    {!member.has_account && <button className="link" disabled={saving} onClick={() => resetPassword(member)}>Generate login</button>}
                    <button className="link danger" disabled={saving} onClick={() => remove(member)}>Remove</button>
                  </td>}
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

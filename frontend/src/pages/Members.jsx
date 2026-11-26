import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../ctx.js";
import { Empty, Msg } from "../ui.jsx";

export default function Members() {
  const { user, info, ym } = useApp();
  const [list, setList] = useState([]);
  const [f, setF] = useState({ name: "", phone: "" });
  const [msg, setMsg] = useState("");
  const now = new Date();
  const isCurrentMonth = ym.year === now.getFullYear() && ym.month === now.getMonth() + 1;
  const canEdit = user.is_admin || (isCurrentMonth
    ? Boolean(info?.can_manage && !info.is_finalized)
    : user.can_manage_now);
  const load = () => api("/members").then(setList).catch((e) => setMsg(e.message));
  useEffect(() => { load(); }, []);
  const add = async (e) => {
    e.preventDefault();
    try { await api("/members", { method: "POST", body: f }); setF({ name: "", phone: "" }); setMsg(""); load(); } catch (x) { setMsg(x.message); }
  };
  const remove = async (m) => {
    if (!confirm(`Remove ${m.name}? Their past deposits and meals stay in earlier reports.`)) return;
    try { await api(`/members/${m.id}`, { method: "DELETE" }); setMsg(""); load(); } catch (x) { setMsg(x.message); }
  };
  return (
    <>
      <h2>Members <small>{list.length} active</small></h2>
      {!canEdit && <p className="hint">View-only. The admin or this month’s assigned manager can manage members.</p>}
      {canEdit && <form className="panel row" onSubmit={add}>
        <label>Name<input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label>Phone<input value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></label>
        <button className="primary">Add member</button>
      </form>}
      <Msg text={msg} />
      <section className="panel">
        {list.length === 0 ? <Empty>{canEdit ? "No members yet. Add the first one above." : "No members have been added yet."}</Empty> : (
          <table><thead><tr><th>Name</th><th>Phone</th><th>Joined</th><th>Account</th>{canEdit && <th />}</tr></thead>
            <tbody>{list.map((m) => (
              <tr key={m.id}><td>{m.name}</td><td>{m.phone || "–"}</td><td>{m.joined}</td><td>{m.has_account ? "Has login" : "No login"}</td>
                {canEdit && <td className="r"><button className="link danger" onClick={() => remove(m)}>Remove</button></td>}</tr>))}</tbody></table>)}
      </section>
    </>
  );
}

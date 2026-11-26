import { useEffect, useState } from "react";
import { api, fmt, iso } from "../api.js";
import { useApp } from "../ctx.js";
import { Empty, Msg } from "../ui.jsx";

export default function Deposits() {
  const { ym, user, canManage } = useApp();
  const [members, setMembers] = useState([]);
  const [rows, setRows] = useState([]);
  const [sum, setSum] = useState(null);
  const [filter, setFilter] = useState("");
  const [f, setF] = useState({ member_id: "", amount: "", action: "add", note: "", date: iso(new Date()) });
  const [msg, setMsg] = useState("");
  const q = `year=${ym.year}&month=${ym.month}`;
  const load = () => {
    api(`/deposits?${q}${filter ? `&member_id=${filter}` : ""}`).then(setRows).catch((e) => setMsg(e.message));
    api(`/summary?${q}`).then(setSum);
  };
  useEffect(() => { api("/members").then((m) => { setMembers(m); setF((p) => ({ ...p, member_id: user.member_id || m[0]?.id || "" })); }); }, []);
  useEffect(load, [ym, filter]);
  const save = async (e) => {
    e.preventDefault();
    try { await api("/deposits", { method: "POST", body: { ...f, member_id: Number(f.member_id) } }); setF({ ...f, amount: "", note: "" }); setMsg(""); load(); } catch (x) { setMsg(x.message); }
  };
  return (
    <>
      <h2>Deposits</h2>
      {!canManage && <p className="hint">View-only. The admin or this month’s assigned manager can record deposits.</p>}
      {canManage && <form className="panel row" onSubmit={save}>
        <label>Member<select value={f.member_id} onChange={(e) => setF({ ...f, member_id: e.target.value })}>{members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
        <label>Amount (৳)<input type="number" min="0.01" step="0.01" required value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} /></label>
        <label>Action<select value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })}><option value="add">Add to deposit</option><option value="reduce">Reduce deposit</option></select></label>
        <label>Date<input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} /></label>
        <label>Note<input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></label>
        <button className="primary">Save deposit</button>
      </form>}
      <Msg text={msg} />
      <div className="cols">
        <section className="panel">
          <h3>Contribution by member</h3>
          {sum && <table><tbody>{sum.members.map((m) => <tr key={m.member_id}><td>{m.name}</td><td className="r num">৳ {fmt(m.deposit)}</td></tr>)}
            <tr className="total"><td>Total collected</td><td className="r num">৳ {fmt(sum.total_deposit)}</td></tr></tbody></table>}
        </section>
        <section className="panel wide-2">
          <h3>Transactions
            <select className="inline" value={filter} onChange={(e) => setFilter(e.target.value)}><option value="">All members</option>{members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></h3>
          {rows.length === 0 ? <Empty>No deposits recorded this month.</Empty> : (
            <table><thead><tr><th>Date &amp; time</th><th>Member</th><th>Note</th><th className="r">Amount</th></tr></thead>
              <tbody>{rows.map((r) => <tr key={r.id}><td>{r.at}</td><td>{r.member}</td><td>{r.note || "–"}</td><td className={"r num " + (r.amount < 0 ? "neg" : "")}>{fmt(r.amount)}</td></tr>)}</tbody></table>)}
        </section>
      </div>
    </>
  );
}

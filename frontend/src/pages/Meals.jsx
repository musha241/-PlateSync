import { useEffect, useState } from "react";
import { api, iso } from "../api.js";
import { useApp } from "../ctx.js";
import { Msg } from "../ui.jsx";

export default function Meals() {
  const { ym, canManage } = useApp();
  const [day, setDay] = useState(iso(new Date()));
  const [entries, setEntries] = useState([]);
  const [matrix, setMatrix] = useState(null);
  const [msg, setMsg] = useState({ text: "", ok: false });
  const loadMatrix = () => api(`/meal-matrix?year=${ym.year}&month=${ym.month}`).then(setMatrix);
  useEffect(() => { api(`/meals/${day}`).then((r) => setEntries(r.entries)); setMsg({ text: "", ok: false }); }, [day]);
  useEffect(() => { loadMatrix(); }, [ym]);
  const total = entries.reduce((a, e) => a + Number(e.count || 0), 0);
  const setCount = (id, v) => setEntries(entries.map((e) => (e.member_id === id ? { ...e, count: v } : e)));
  const save = async () => {
    try {
      const r = await api(`/meals/${day}`, { method: "PUT", body: { entries: entries.map((e) => ({ member_id: e.member_id, count: Number(e.count || 0) })) } });
      setEntries(r.entries); setMsg({ text: `Saved. ${r.total} meals on ${day}.`, ok: true }); loadMatrix();
    } catch (x) { setMsg({ text: x.message, ok: false }); }
  };
  const days = matrix ? Array.from({ length: matrix.days }, (_, i) => i + 1) : [];
  return (
    <>
      <h2>Daily meals</h2>
      {!canManage && <p className="hint">View-only. The admin or this month’s assigned manager can edit meal records.</p>}
      <section className="panel">
        <div className="row"><label>Date<input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></label><p className="big">Total <span className="num">{total}</span> meals</p></div>
        <table><thead><tr><th>Member</th><th className="r">Meals</th></tr></thead>
          <tbody>{entries.map((e) => (
            <tr key={e.member_id}><td>{e.name}</td><td className="r"><input className="count" type="number" min="0" max="20" step="0.5" value={e.count} disabled={!canManage} onChange={(ev) => setCount(e.member_id, ev.target.value)} /></td></tr>))}</tbody></table>
        <Msg {...msg} />
        {canManage && <button className="primary" onClick={save}>Save meals for this day</button>}
      </section>
      <section className="panel">
        <h3>Meal record for the month</h3>
        {matrix && <div className="scroll"><table className="grid">
          <thead><tr><th>Member</th>{days.map((d) => <th key={d} className="r">{d}</th>)}<th className="r">Total</th></tr></thead>
          <tbody>{matrix.members.map((m) => <tr key={m.id}><td>{m.name}</td>{days.map((d) => <td key={d} className="r num dim">{m.meals[d] || ""}</td>)}<td className="r num"><strong>{m.total}</strong></td></tr>)}
            <tr className="total"><td>All members</td>{days.map((d) => <td key={d} className="r num">{matrix.day_totals[d] || ""}</td>)}<td className="r num">{Object.values(matrix.day_totals).reduce((a, b) => a + b, 0)}</td></tr></tbody>
        </table></div>}
      </section>
    </>
  );
}

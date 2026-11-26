import { useEffect, useState } from "react";
import { addDays, api, fmt, iso } from "../api.js";
import { useApp } from "../ctx.js";
import { Empty, Msg } from "../ui.jsx";

export default function Market() {
  const { ym, canManage } = useApp();
  const [members, setMembers] = useState([]);
  const [hist, setHist] = useState([]);
  const [f, setF] = useState({ date: iso(new Date()), shopper_id: "", second_shopper_id: "", items: [{ name: "", price: "" }] });
  const [sched, setSched] = useState({
    day: addDays(iso(new Date()), 1), member_id: null, name: null,
    second_member_id: null, second_name: null, suggestions: [], unavailable: [],
  });
  const [msg, setMsg] = useState({ text: "", ok: false });
  const load = () => api(`/shopping?year=${ym.year}&month=${ym.month}`).then(setHist);
  useEffect(() => { api("/members").then(setMembers); }, []);
  useEffect(() => { load(); }, [ym]);
  const loadSchedule = () => api(`/schedule/${sched.day}`).then((r) => setSched((s) => ({ ...s, ...r })));
  useEffect(() => { loadSchedule().catch(fail); }, [sched.day]);
  const fail = (x) => setMsg({ text: x.message, ok: false });
  const setItem = (i, k, v) => setF({ ...f, items: f.items.map((it, n) => (n === i ? { ...it, [k]: v } : it)) });
  const total = f.items.reduce((a, i) => a + Number(i.price || 0), 0);

  const save = async (e) => {
    e.preventDefault();
    try {
      await api("/shopping", { method: "POST", body: {
        date: f.date,
        shopper_id: f.shopper_id ? Number(f.shopper_id) : null,
        second_shopper_id: f.second_shopper_id ? Number(f.second_shopper_id) : null,
        items: f.items.filter((i) => i.name.trim()).map((i) => ({ name: i.name, price: Number(i.price || 0) })),
      } });
      setF({ ...f, items: [{ name: "", price: "" }] }); setMsg({ text: "Shopping saved.", ok: true }); load(); loadSchedule();
    } catch (x) { fail(x); }
  };
  const del = async (id) => { if (confirm("Delete this shopping entry?")) { try { await api(`/shopping/${id}`, { method: "DELETE" }); load(); loadSchedule(); } catch (x) { fail(x); } } };
  const saveSched = async () => {
    try {
      const r = await api(`/schedule/${sched.day}`, { method: "PUT", body: {
        second_member_id: sched.second_member_id ? Number(sched.second_member_id) : null,
      } });
      setSched((s) => ({ ...s, ...r }));
      setMsg({ text: "Second shopper assignment saved.", ok: true });
    } catch (x) { fail(x); }
  };
  const setUnavailable = async (memberId, unavailable) => {
    try {
      const r = await api(`/schedule/${sched.day}/availability`, {
        method: "PUT", body: { member_id: memberId, unavailable },
      });
      setSched((s) => ({ ...s, ...r }));
      setMsg({ text: unavailable ? `${sched.name} marked unavailable. ${r.name ? `${r.name} is now the primary suggestion.` : "No available shoppers remain."}` : "Shopper marked available.", ok: true });
    } catch (x) { fail(x); }
  };
  const monthTotal = hist.reduce((a, h) => a + h.total, 0);
  return (
    <>
      <h2>Market &amp; shopping schedule</h2>
      {!canManage && <p className="hint">View-only. The admin or this month’s assigned manager can update shopping and schedules.</p>}
      <Msg {...msg} />
      <div className="cols">
        {canManage && <form className="panel wide-2" onSubmit={save}>
          <h3>Record grocery shopping</h3>
          <div className="row">
            <label>Date<input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} /></label>
            <label>Shopper 1<select value={f.shopper_id} onChange={(e) => setF({
              ...f, shopper_id: e.target.value,
              second_shopper_id: e.target.value === f.second_shopper_id ? "" : f.second_shopper_id,
            })}><option value="">Choose…</option>{members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
            <label>Shopper 2 (optional)<select value={f.second_shopper_id} disabled={!f.shopper_id} onChange={(e) => setF({ ...f, second_shopper_id: e.target.value })}><option value="">None</option>{members.filter((m) => String(m.id) !== f.shopper_id).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          </div>
          {f.items.map((it, i) => (
            <div className="row" key={i}>
              <label>Item<input value={it.name} onChange={(e) => setItem(i, "name", e.target.value)} placeholder="e.g. Rice 5kg" /></label>
              <label>Price (৳)<input type="number" min="0" step="0.01" value={it.price} onChange={(e) => setItem(i, "price", e.target.value)} /></label>
              {f.items.length > 1 && <button type="button" className="link danger" onClick={() => setF({ ...f, items: f.items.filter((_, n) => n !== i) })}>Remove</button>}
            </div>))}
          <p><button type="button" className="link" onClick={() => setF({ ...f, items: [...f.items, { name: "", price: "" }] })}>Add another item</button></p>
          <p className="big">Total <span className="num">৳ {fmt(total)}</span></p>
          <button className="primary">Save shopping</button>
        </form>}
        <section className="panel">
          <h3>Suggested shoppers</h3>
          <label>Date<input type="date" value={sched.day} onChange={(e) => setSched({ ...sched, day: e.target.value })} /></label>
          <p className="big">Primary: {sched.name || "No available shopper"}</p>
          {sched.suggestions[0] && <p className="hint">All-time spend: ৳ {fmt(sched.suggestions[0].total_spent)}</p>}
          {sched.suggestions[1] && <p>Next suggestion: {sched.suggestions[1].name} (৳ {fmt(sched.suggestions[1].total_spent)})</p>}
          {sched.second_name && <p>Second shopper: {sched.second_name}</p>}
          {canManage && sched.member_id && <button className="link danger" onClick={() => setUnavailable(sched.member_id, true)}>Mark primary unavailable</button>}
          {sched.unavailable.map((m) => (
            <p key={m.member_id}>{m.name} unavailable{canManage && <> · <button className="link" onClick={() => setUnavailable(m.member_id, false)}>Mark available</button></>}</p>
          ))}
          {canManage && <>
            <label>Second shopper (optional)<select value={sched.second_member_id || ""} disabled={!sched.member_id} onChange={(e) => setSched({ ...sched, second_member_id: e.target.value || null })}>
              <option value="">None</option>
              {members.filter((m) => m.id !== sched.member_id && !sched.unavailable.some((unavailableMember) => unavailableMember.member_id === m.id)).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select></label>
            <button className="primary" disabled={!sched.member_id} onClick={saveSched}>Save second shopper</button>
          </>}
        </section>
      </div>
      <section className="panel">
        <h3>Shopping history <span className="num">৳ {fmt(monthTotal)} this month</span></h3>
        {hist.length === 0 ? <Empty>No shopping recorded this month.</Empty> : (
          <table><thead><tr><th>Date</th><th>Shopper</th><th>Items</th><th className="r">Total</th>{canManage && <th />}</tr></thead>
            <tbody>{hist.map((h) => (
              <tr key={h.id}><td>{h.date}</td><td>{h.shopper}</td><td>{h.items.map((i) => `${i.name} (${fmt(i.price)})`).join(", ")}</td><td className="r num">{fmt(h.total)}</td>
                {canManage && <td className="r"><button className="link danger" onClick={() => del(h.id)}>Delete</button></td>}</tr>))}</tbody></table>)}
      </section>
    </>
  );
}

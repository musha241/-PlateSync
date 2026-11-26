import { useEffect, useState } from "react";
import { addDays, api, iso } from "../api.js";
import { useApp } from "../ctx.js";
import { Empty, Msg } from "../ui.jsx";

const MEALS = [["breakfast", "Breakfast"], ["lunch", "Lunch"], ["dinner", "Dinner"]];

export default function Planner() {
  const { canManage, user } = useApp();
  const [day, setDay] = useState(addDays(iso(new Date()), 1));
  const [entries, setEntries] = useState([]);
  const [dirtyPlanIds, setDirtyPlanIds] = useState([]);
  const [myPlan, setMyPlan] = useState(null);
  const [myMsg, setMyMsg] = useState({ text: "", ok: false });
  const [items, setItems] = useState([]);
  const [nf, setNf] = useState({ name: "", quantity: "" });
  const [msg, setMsg] = useState({ text: "", ok: false });
  const loadList = () => api(`/shoplist/${day}`).then(setItems);
  const fail = (x) => setMsg({ text: x.message, ok: false });

  useEffect(() => {
    setEntries([]);
    setDirtyPlanIds([]);
    setMyPlan(null);
    setMyMsg({ text: "", ok: false });
    api(`/plan/${day}`).then((r) => setEntries(r.entries)).catch(fail);
    loadList().catch(fail);
    if (user.member_id) {
      api(`/my-plan/${day}`).then(setMyPlan).catch((x) => setMyMsg({ text: x.message, ok: false }));
    }
    setMsg({ text: "", ok: false });
  }, [day, user.member_id]);

  const total = entries.reduce((a, e) => a + Number(e.count || 0), 0);

  const savePlan = async () => {
    try {
      const r = await api(`/plan/${day}`, {
        method: "PUT",
        body: {
          entries: entries.filter((e) => dirtyPlanIds.includes(e.member_id)).map((e) => ({
            member_id: e.member_id,
            breakfast: Boolean(e.breakfast),
            lunch: Boolean(e.lunch),
            dinner: Boolean(e.dinner),
          })),
        },
      });
      setEntries(r.entries);
      setDirtyPlanIds([]);
      setMsg({ text: `Plan saved: ${r.total} meals.`, ok: true });
    } catch (x) {
      fail(x);
    }
  };

  const saveMyPlan = async () => {
    try {
      const choices = Object.fromEntries(MEALS.map(([field]) => [field, Boolean(myPlan[field])]));
      const r = await api(`/my-plan/${day}`, { method: "PUT", body: choices });
      setMyPlan(r);
      setMyMsg({ text: "Your meal choices are saved.", ok: true });
    } catch (x) {
      setMyMsg({ text: x.message, ok: false });
    }
  };

  const changePlanChoice = (memberId, field, value) => {
    setEntries(entries.map((entry) => {
      if (entry.member_id !== memberId) return entry;
      const updated = { ...entry, [field]: value, legacy_count: 0 };
      updated.count = MEALS.reduce((count, [meal]) => count + Number(updated[meal]), 0);
      return updated;
    }));
    setDirtyPlanIds((ids) => ids.includes(memberId) ? ids : [...ids, memberId]);
  };

  const addItem = async (e) => { e.preventDefault(); try { await api(`/shoplist/${day}`, { method: "POST", body: nf }); setNf({ name: "", quantity: "" }); loadList(); } catch (x) { fail(x); } };
  const patch = async (it, body) => { try { await api(`/shoplist/item/${it.id}`, { method: "PATCH", body }); loadList(); } catch (x) { fail(x); } };
  const edit = (it) => { const name = prompt("Item name", it.name); if (name === null) return; const quantity = prompt("Quantity", it.quantity); if (quantity === null) return; patch(it, { name, quantity }); };
  const del = async (it) => { try { await api(`/shoplist/item/${it.id}`, { method: "DELETE" }); loadList(); } catch (x) { fail(x); } };

  return (
    <>
      <h2>Next-day plan</h2>
      {!canManage && <p className="hint">View-only for shared plans and the grocery list. The admin or this month’s assigned manager can edit them.</p>}
      <label className="solo">Plan for<input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></label>
      <Msg {...msg} />
      {user.member_id && <section className="panel">
        <h3>Your meal choices</h3>
        <p className="hint">Choose one serving or none for each meal. Breakfast and lunch close at 12:00 AM on the meal date; dinner closes at 3:00 PM that day.</p>
        {myPlan && <>
          <div className="row">
            {MEALS.map(([field, label]) => (
              <label key={field}>
                <input type="checkbox" checked={Boolean(myPlan[field])} disabled={!myPlan.editable[field]}
                  onChange={(e) => setMyPlan({ ...myPlan, [field]: e.target.checked })} />
                {label}
              </label>
            ))}
          </div>
          {myPlan.legacy_count > 0 && <p className="hint">An older aggregate plan has {myPlan.legacy_count} meals, but its meal types are unknown.</p>}
          <Msg {...myMsg} />
          <button className="primary" disabled={!Object.values(myPlan.editable).some(Boolean)} onClick={saveMyPlan}>Save my choices</button>
        </>}
      </section>}
      <div className="cols">
        <section className="panel">
          <h3>Expected meals <span className="num">{total}</span></h3>
          {canManage ? <>
            <p className="hint">As the admin or assigned manager, you can update any member’s choices, including after the deadlines.</p>
            <table><thead><tr><th>Member</th>{MEALS.map(([, label]) => <th key={label}>{label}</th>)}<th className="r">Total</th></tr></thead>
              <tbody>{entries.map((entry) => (
                <tr key={entry.member_id}>
                  <td>{entry.name}</td>
                  {MEALS.map(([field, label]) => <td key={field}><input aria-label={`${entry.name} ${label}`} type="checkbox" checked={Boolean(entry[field])}
                    onChange={(e) => changePlanChoice(entry.member_id, field, e.target.checked)} /></td>)}
                  <td className="r num">{entry.legacy_count > 0 ? `Legacy ${entry.legacy_count}` : entry.count}</td>
                </tr>))}</tbody>
            </table>
            <button className="primary" disabled={!dirtyPlanIds.length} onClick={savePlan}>Save plan</button>
          </> : (
            <table><tbody>{entries.map((entry) => (
              <tr key={entry.member_id}><td>{entry.name}</td><td className="r num">{entry.count}</td></tr>))}</tbody></table>
          )}
        </section>
        <section className="panel wide-2">
          <h3>Grocery list</h3>
          {canManage && <form className="row" onSubmit={addItem}>
            <label>Item<input required value={nf.name} onChange={(e) => setNf({ ...nf, name: e.target.value })} /></label>
            <label>Quantity<input value={nf.quantity} onChange={(e) => setNf({ ...nf, quantity: e.target.value })} placeholder="e.g. 2 kg" /></label>
            <button className="primary">Add item</button>
          </form>}
          {items.length === 0 ? <Empty>The list is empty. Add what tomorrow's meals need.</Empty> : (
            <ul className="checks">{items.map((it) => (
              <li key={it.id} className={it.done ? "done" : ""}>
                <label><input type="checkbox" checked={it.done} disabled={!canManage} onChange={canManage ? () => patch(it, { done: !it.done }) : undefined} />{it.name}{it.quantity && <em> – {it.quantity}</em>}</label>
                {canManage && <span><button className="link" onClick={() => edit(it)}>Edit</button><button className="link danger" onClick={() => del(it)}>Remove</button></span>}
              </li>))}</ul>)}
        </section>
      </div>
    </>
  );
}

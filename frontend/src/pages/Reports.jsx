import { useEffect, useState } from "react";
import { api, fmt } from "../api.js";
import { useApp } from "../ctx.js";
import { Msg, Stat } from "../ui.jsx";

export default function Reports() {
  const { ym, info, user, loadInfo } = useApp();
  const [s, setS] = useState(null);
  const [members, setMembers] = useState([]);
  const [mgr, setMgr] = useState("");
  const [msg, setMsg] = useState("");
  const load = () => api(`/summary?year=${ym.year}&month=${ym.month}`).then(setS).catch((e) => setMsg(e.message));
  useEffect(() => { load(); }, [ym]);
  useEffect(() => { api("/members").then(setMembers); }, []);
  useEffect(() => { setMgr(info?.manager_id || ""); }, [info]);
  const act = (p) => async () => { try { await p(); setMsg(""); loadInfo(); } catch (x) { setMsg(x.message); } };
  const assign = act(() => api(`/months/${ym.year}/${ym.month}/manager`, { method: "PUT", body: { member_id: Number(mgr) } }));
  const lock = act(() => api(`/months/${ym.year}/${ym.month}/finalize`, { method: "PUT", body: { finalized: !info.is_finalized } }));
  if (!s) return <Msg text={msg} />;
  return (
    <>
      <h2>Monthly report <small>{ym.year}-{String(ym.month).padStart(2, "0")}</small></h2>
      <Msg text={msg} />
      <section className="panel row">
        {user.is_admin && <>
          <label>Manager for this month<select value={mgr} onChange={(e) => setMgr(e.target.value)}><option value="">Choose…</option>{members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          <button className="primary" disabled={!mgr || info?.is_finalized} onClick={assign}>Assign manager</button></>}
        {info && (user.is_admin || (info.can_manage && !info.is_finalized)) && <button onClick={lock}>{info.is_finalized ? "Reopen month" : "Finalize month"}</button>}
        <button onClick={() => window.print()}>Print report</button>
      </section>
      <section className="stats">
        <Stat label="Total deposits" value={`৳ ${fmt(s.total_deposit)}`} />
        <Stat label="Total market" value={`৳ ${fmt(s.total_market)}`} />
        <Stat label="Total meals" value={s.total_meals} />
        <Stat label="Meal rate" value={`৳ ${fmt(s.meal_rate)}`} hint="market ÷ meals" />
        <Stat label="Remaining mess fund" value={`৳ ${fmt(s.remaining_fund)}`} tone={s.remaining_fund < 0 ? "neg" : "pos"} hint="deposits − market" />
      </section>
      <section className="panel">
        <h3>Member balances</h3>
        <table><thead><tr><th>Member</th><th className="r">Deposit</th><th className="r">Meals</th><th className="r">Meal cost</th><th className="r">Balance</th><th>Status</th></tr></thead>
          <tbody>{s.members.map((m) => (
            <tr key={m.member_id}><td>{m.name}{!m.active && <small> (removed)</small>}</td><td className="r num">{fmt(m.deposit)}</td><td className="r num">{m.meals}</td><td className="r num">{fmt(m.cost)}</td>
              <td className={"r num " + (m.status === "negative" ? "neg" : "pos")}>{fmt(m.balance)}</td>
              <td>{m.status === "positive" ? "Money remaining" : m.status === "negative" ? "Needs to deposit more" : "Settled"}</td></tr>))}
            <tr className="total"><td>Total</td><td className="r num">{fmt(s.total_deposit)}</td><td className="r num">{s.total_meals}</td><td className="r num">{fmt(s.members.reduce((a, m) => a + m.cost, 0))}</td><td className="r num">{fmt(s.members.reduce((a, m) => a + m.balance, 0))}</td><td /></tr></tbody></table>
        <p className="hint">The mess fund and a member's balance are different: the fund is all deposits minus all market spending; a balance is one member's deposits minus their own meal cost.</p>
      </section>
      <section className="panel">
        <h3>Day by day</h3>
        <table><thead><tr><th>Date</th><th className="r">Meals</th><th className="r">Market</th><th className="r">Daily meal rate</th></tr></thead>
          <tbody>{s.daily.map((d) => <tr key={d.date}><td>{d.date}</td><td className="r num">{d.meals}</td><td className="r num">{fmt(d.market)}</td><td className="r num">{fmt(d.rate)}</td></tr>)}</tbody></table>
      </section>
    </>
  );
}

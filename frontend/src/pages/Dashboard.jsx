import { useEffect, useState } from "react";
import { api, fmt } from "../api.js";
import { useApp } from "../ctx.js";
import { Empty, Msg, Stat } from "../ui.jsx";

export default function Dashboard() {
  const { ym, canManage } = useApp();
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const load = () => Promise.all([
    api("/dashboard"),
    api(`/summary?year=${ym.year}&month=${ym.month}`),
  ]).then(([dashboard, summary]) => {
    setD({ ...dashboard, summary });
    setErr("");
  }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, [ym]);
  if (err) return <Msg text={err} />;
  if (!d) return <p>Loading…</p>;
  const s = d.summary;
  const tick = async (it) => {
    try {
      await api(`/shoplist/item/${it.id}`, { method: "PATCH", body: { done: !it.done } });
      load();
    } catch (e) {
      setErr(e.message);
    }
  };
  const dateLabel = (date) => new Date(`${date}T00:00:00`).toLocaleDateString(undefined, {
    weekday: "long", year: "numeric", month: "long", day: "numeric",
  });
  const tomorrowLabel = dateLabel(d.tomorrow);
  const mealLabels = [["breakfast", "Breakfast"], ["lunch", "Lunch"], ["dinner", "Dinner"]];
  const tomorrowMenu = d.upcoming_menus[0];
  const legacyMealsTomorrow = d.plan.legacy_total;
  return (
    <>
      <h2>Dashboard <small>{new Date(ym.year, ym.month - 1).toLocaleDateString(undefined, { month: "long", year: "numeric" })}</small></h2>
      <section className="stats">
        <Stat label="Members" value={s.total_members} />
        <Stat label="Total deposits" value={`৳ ${fmt(s.total_deposit)}`} />
        <Stat label="Market expenses" value={`৳ ${fmt(s.total_market)}`} />
        <Stat label="Meal rate" value={`৳ ${fmt(s.meal_rate)}`} hint={`${s.total_meals} meals so far`} />
        <Stat label="Mess fund left" value={`৳ ${fmt(s.remaining_fund)}`} tone={s.remaining_fund < 0 ? "neg" : "pos"} />
      </section>
      <div className="cols">
        <section className="panel">
          <h3>Tomorrow's shopping</h3>
          <p className="big">{[d.shopper.name, d.shopper.second_name].filter(Boolean).join(" + ") || "No one assigned yet"}</p>
          {d.shoplist.length === 0 ? <Empty>No items listed for tomorrow. Add them under Next-day plan.</Empty> : (
            <ul className="checks">{d.shoplist.map((it) => (
              <li key={it.id} className={it.done ? "done" : ""}>
                <label><input type="checkbox" checked={it.done} disabled={!canManage} onChange={canManage ? () => tick(it) : undefined} />{it.name}{it.quantity && <em> – {it.quantity}</em>}</label>
              </li>))}</ul>)}
        </section>
        <section className="panel">
          <h3 className="plan-heading">Tomorrow's expected meals <small className="plan-date">{tomorrowLabel}</small></h3>
          <div className="expected-meal-grid">
            {mealLabels.map(([meal, title]) => (
              <section key={meal} className={`expected-meal-card expected-meal-${meal}`}>
                <div className="expected-meal-title">
                  <strong>{title}</strong>
                  <span>{d.plan.meal_counts[meal]} {d.plan.meal_counts[meal] === 1 ? "meal" : "meals"}</span>
                </div>
                <p>{tomorrowMenu[meal] || "No dishes planned yet."}</p>
              </section>
            ))}
          </div>
          {legacyMealsTomorrow > 0 && <p className="hint legacy-meal-hint">
            {legacyMealsTomorrow} meal(s) from older plans have no breakfast/lunch/dinner breakdown.
          </p>}
        </section>
        <section className="panel wide">
          <h3>Upcoming 3 days' meal dishes</h3>
          <div className="scroll">
            <table className="upcoming-meals-table">
              <thead><tr><th>Date</th>{mealLabels.map(([, title]) => <th key={title}>{title}</th>)}</tr></thead>
              <tbody>{d.upcoming_menus.map((day) => (
                <tr key={day.date}>
                  <td>{dateLabel(day.date)}</td>
                  {mealLabels.map(([meal]) => <td key={meal} className="menu-dish">{day[meal] || "—"}</td>)}
                </tr>
              ))}</tbody>
            </table>
          </div>
        </section>
        <section className="panel">
          <h3>Today</h3>
          <table><tbody>
            <tr><td>Meals eaten</td><td className="r num">{d.today_meals}</td></tr>
            <tr><td>Market spent</td><td className="r num">৳ {fmt(d.today_market)}</td></tr>
            <tr><td>Today's meal rate</td><td className="r num">৳ {fmt(d.today_rate)}</td></tr>
          </tbody></table>
        </section>
        <section className="panel wide">
          <h3>Member balances this month</h3>
          <table>
            <thead><tr><th>Member</th><th className="r">Meals</th><th className="r">Deposit</th><th className="r">Meal cost</th><th className="r">Balance</th></tr></thead>
            <tbody>{s.members.map((m) => (
              <tr key={m.member_id}><td>{m.name}</td><td className="r num">{m.meals}</td><td className="r num">{fmt(m.deposit)}</td><td className="r num">{fmt(m.cost)}</td>
                <td className={"r num " + (m.status === "negative" ? "neg" : m.status === "positive" ? "pos" : "")}>{fmt(m.balance)} <small>{m.status === "negative" ? "must deposit" : m.status === "positive" ? "remaining" : ""}</small></td></tr>))}</tbody>
          </table>
        </section>
      </div>
    </>
  );
}

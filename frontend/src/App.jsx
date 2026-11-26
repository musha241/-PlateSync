import { useCallback, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { api } from "./api.js";
import { Ctx } from "./ctx.js";
import { Copyright } from "./ui.jsx";
import ChangePasswordModal from "./ChangePasswordModal.jsx";
import ChangeUsernameModal from "./ChangeUsernameModal.jsx";
import Auth from "./pages/Auth.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Members from "./pages/Members.jsx";
import Deposits from "./pages/Deposits.jsx";
import Meals from "./pages/Meals.jsx";
import Market from "./pages/Market.jsx";
import Planner from "./pages/Planner.jsx";
import Reports from "./pages/Reports.jsx";

const NAV = [
  ["/", "Dashboard"], ["/members", "Members"], ["/deposits", "Deposits"], ["/meals", "Meals"],
  ["/market", "Market & schedule"], ["/planner", "Next-day plan"], ["/reports", "Monthly report"],
];

export default function App() {
  const now = new Date();
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(false);
  const [ym, setYm] = useState({ year: now.getFullYear(), month: now.getMonth() + 1 });
  const [info, setInfo] = useState(null);
  const [resetting, setResetting] = useState(false);
  const [passwordModalOpen, setPasswordModalOpen] = useState(false);
  const [usernameModalOpen, setUsernameModalOpen] = useState(false);

  useEffect(() => {
    if (!localStorage.getItem("token")) return setReady(true);
    api("/auth/me").then(setUser).catch(() => localStorage.removeItem("token")).finally(() => setReady(true));
  }, []);

  const loadInfo = useCallback(() => {
    if (user) {
      setInfo(null);
      api(`/months/${ym.year}/${ym.month}`).then(setInfo).catch(() => setInfo(null));
    }
  }, [user, ym]);
  useEffect(loadInfo, [loadInfo]);

  const signIn = (res) => { localStorage.setItem("token", res.token); setUser(res.user); };
  const signOut = () => { localStorage.removeItem("token"); setUser(null); setInfo(null); };
  const resetAppData = async () => {
    const confirmed = window.confirm(
      "This permanently deletes all members, records, plans, schedules, shopping lists, and other login accounts. Your current admin login will be preserved. Continue?",
    );
    if (!confirmed) return;
    setResetting(true);
    try {
      await api("/admin/reset", { method: "POST" });
      window.location.reload();
    } catch (e) {
      window.alert(e.message);
      setResetting(false);
    }
  };

  if (!ready) return <p className="boot">Loading…</p>;
  if (!user) return <Auth onAuth={signIn} />;

  const selectedInfo = info?.year === ym.year && info?.month === ym.month ? info : null;
  const canManage = user.is_admin || Boolean(selectedInfo?.can_manage && !selectedInfo.is_finalized);
  const mval = `${ym.year}-${String(ym.month).padStart(2, "0")}`;
  return (
    <Ctx.Provider value={{ user, ym, info: selectedInfo, canManage, loadInfo }}>
      <div className="shell">
        <aside className="side">
          <h1 className="brand"><NavLink to="/" className="brand-link"><img className="brand-logo" src="/platesync-logo-on-dark.png" alt="PlateSync dashboard" /></NavLink></h1>
          <nav>{NAV.map(([to, label]) => <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>)}</nav>
          <div className="who">
            <strong className="who-name">{user.name}</strong>
            <span className="who-handle">@{user.username}</span>
            <span className="role-badge">{user.is_admin ? "Admin" : user.can_manage_now ? "Manager this month" : "Member"}</span>
            {user.is_admin && <button className="link danger" disabled={resetting} onClick={resetAppData}>Reset all app data</button>}
            <button className="link" onClick={() => setUsernameModalOpen(true)}>Change username</button>
            <button className="link" onClick={() => setPasswordModalOpen(true)}>Change password</button>
            <button className="link signout" onClick={signOut}>Sign out</button>
          </div>
        </aside>
        <main className="main">
          <header className="bar">
            <label>Month
              <input type="month" value={mval} onChange={(e) => {
                const [y, m] = e.target.value.split("-").map(Number);
                if (y && m) setYm({ year: y, month: m });
              }} />
            </label>
            {selectedInfo && (
              <p className="monthinfo">
                Manager: <strong>{selectedInfo.manager_name || "not assigned"}</strong>
                {selectedInfo.is_finalized && <span className="badge lock">Finalized</span>}
              </p>
            )}
          </header>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/members" element={<Members />} />
            <Route path="/deposits" element={<Deposits />} />
            <Route path="/meals" element={<Meals />} />
            <Route path="/market" element={<Market />} />
            <Route path="/planner" element={<Planner />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
          <Copyright className="app-copyright" />
        </main>
      </div>
      {passwordModalOpen && <ChangePasswordModal onClose={() => setPasswordModalOpen(false)} />}
      {usernameModalOpen && <ChangeUsernameModal
        currentUsername={user.username}
        onClose={() => setUsernameModalOpen(false)}
        onUpdated={(username) => setUser((current) => ({ ...current, username }))}
      />}
    </Ctx.Provider>
  );
}

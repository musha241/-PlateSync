import { useCallback, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api } from "./api.js";
import { Ctx } from "./ctx.js";
import { Copyright } from "./ui.jsx";
import Auth from "./pages/Auth.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Members from "./pages/Members.jsx";
import Deposits from "./pages/Deposits.jsx";
import Meals from "./pages/Meals.jsx";
import Market from "./pages/Market.jsx";
import Planner from "./pages/Planner.jsx";
import Reports from "./pages/Reports.jsx";
import Profile from "./pages/Profile.jsx";
import AdminAudit from "./pages/AdminAudit.jsx";

const NAV = [
  ["/", "Dashboard"], ["/members", "Members"], ["/deposits", "Deposits"], ["/meals", "Meals"],
  ["/market", "Market & schedule"], ["/planner", "Next-day plan"], ["/reports", "Monthly report"], ["/profile", "Profile"],
];

export default function App() {
  const location = useLocation();
  const now = new Date();
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(false);
  const [ym, setYm] = useState({ year: now.getFullYear(), month: now.getMonth() + 1 });
  const [info, setInfo] = useState(null);
  const [resetting, setResetting] = useState(false);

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
  const canManage = user.is_admin || user.is_manager;
  const mval = `${ym.year}-${String(ym.month).padStart(2, "0")}`;
  const onStandalonePage = location.pathname === "/profile" || location.pathname === "/audit";
  const navItems = user.is_admin ? [...NAV, ["/audit", "User log & history"]] : NAV;
  return (
    <Ctx.Provider value={{ user, ym, info: selectedInfo, canManage, loadInfo }}>
      <div className="shell">
        <aside className="side">
          <h1 className="brand"><NavLink to="/" className="brand-link"><img className="brand-logo" src="/platesync-logo-on-dark.png" alt="PlateSync dashboard" /></NavLink></h1>
          <nav>{navItems.map(([to, label]) => <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>)}</nav>
          <div className="who">
            <div className="who-avatar">
              {user.avatar_url
                ? <img src={user.avatar_url} alt="" />
                : <span aria-hidden="true">{(user.name || user.username).charAt(0).toUpperCase()}</span>}
            </div>
            <strong className="who-name">{user.name}</strong>
            <span className="who-handle">@{user.username}</span>
            <span className="role-badge">{user.is_admin ? "Admin" : user.is_manager ? "App manager" : "Member"}</span>
            <NavLink className="profile-link" to="/profile">Manage profile</NavLink>
            <button type="button" className="signout-button" onClick={signOut}>
              <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M10 17l5-5-5-5M15 12H3" />
                <path d="M12 3h7a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-7" />
              </svg>
              <span>Sign out</span>
            </button>
          </div>
        </aside>
        <main className="main">
          {!onStandalonePage && <header className="bar">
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
            </header>}
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/members" element={<Members />} />
            <Route path="/deposits" element={<Deposits />} />
            <Route path="/meals" element={<Meals />} />
            <Route path="/market" element={<Market />} />
            <Route path="/planner" element={<Planner />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/profile" element={<Profile user={user} onUserUpdate={setUser} onReset={resetAppData} resetting={resetting} />} />
            <Route path="/audit" element={user.is_admin ? <AdminAudit /> : <Navigate to="/" />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
          <Copyright className="app-copyright" />
        </main>
      </div>
    </Ctx.Provider>
  );
}

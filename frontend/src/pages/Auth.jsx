import { useState } from "react";
import { api } from "../api.js";
import { Copyright, Msg } from "../ui.jsx";

export default function Auth({ onAuth }) {
  const [mode, setMode] = useState("login"); // login | signup | forgot | reset
  const [f, setF] = useState({ name: "", username: "", email: "", password: "", uid: "", token: "" });
  const [msg, setMsg] = useState({ text: "", ok: false });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const fail = (e) => setMsg({ text: e.message, ok: false });

  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    setMsg({ text: "", ok: false });
    setBusy(true);
    try {
      if (mode === "login") onAuth(await api("/auth/login", { method: "POST", body: { username: f.username, password: f.password } }));
      else if (mode === "signup") onAuth(await api("/auth/signup", { method: "POST", body: { name: f.name, username: f.username, email: f.email, password: f.password } }));
      else if (mode === "forgot") {
        const r = await api("/auth/forgot", { method: "POST", body: { email: f.email } });
        if (r.token) { setF({ ...f, uid: r.uid, token: r.token }); setMode("reset"); setMsg({ text: "Development mode: the reset code is filled in below. In production it is emailed.", ok: true }); }
        else setMsg({ text: r.detail, ok: true });
      } else {
        const r = await api("/auth/reset", { method: "POST", body: { uid: f.uid, token: f.token, password: f.password } });
        setMode("login"); setMsg({ text: r.detail, ok: true });
      }
    } catch (x) { fail(x); }
    finally { setBusy(false); }
  };

  const titles = { login: "Sign in", signup: "Create your account", forgot: "Reset your password", reset: "Choose a new password" };
  return (
    <div className="auth">
      <form className="panel auth-card" onSubmit={submit}>
        <h1 className="brand dark"><img className="brand-logo" src="/platesync-logo.png" alt="PlateSync home and meal management" /></h1>
        <h2>{titles[mode]}</h2>
        {mode === "signup" && <label>Full name<input required value={f.name} onChange={set("name")} /></label>}
        {(mode === "login" || mode === "signup") && <label>{mode === "login" ? "Username or email" : "Username"}<input required value={f.username} onChange={set("username")} autoComplete="username" /></label>}
        {(mode === "signup" || mode === "forgot") && <label>Email<input type="email" required value={f.email} onChange={set("email")} /></label>}
        {mode === "reset" && <>
          <label>Reset user ID<input required value={f.uid} onChange={set("uid")} /></label>
          <label>Reset code<input required value={f.token} onChange={set("token")} /></label>
        </>}
        {mode !== "forgot" && <label>{mode === "reset" ? "New password" : "Password"}<input type="password" required minLength={6} value={f.password} onChange={set("password")} autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>}
        <Msg {...msg} />
        <button className="primary" disabled={busy} aria-busy={busy}>
          {busy
            ? { login: "Signing in…", signup: "Creating account…", forgot: "Sending…", reset: "Saving…" }[mode]
            : { login: "Sign in", signup: "Create account", forgot: "Get reset code", reset: "Save new password" }[mode]}
        </button>
        <p className="auth-links">
          {mode !== "login" && <button type="button" className="link" onClick={() => setMode("login")}>Back to sign in</button>}
          {mode === "login" && <><button type="button" className="link" onClick={() => setMode("signup")}>Create an account</button><button type="button" className="link" onClick={() => setMode("forgot")}>Forgot password?</button></>}
        </p>
        {mode === "signup" && <p className="hint">New accounts are read-only until the admin designates an app manager.</p>}
        <Copyright className="auth-copyright" />
      </form>
    </div>
  );
}

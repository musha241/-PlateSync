import { useState } from "react";
import { api } from "./api.js";
import { Msg } from "./ui.jsx";

export default function ChangeUsernameModal({ currentUsername, onClose, onUpdated }) {
  const [password, setPassword] = useState("");
  const [username, setUsername] = useState(currentUsername);
  const [message, setMessage] = useState({ text: "", ok: false });
  const [saving, setSaving] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setMessage({ text: "", ok: false });
    setSaving(true);
    try {
      const result = await api("/auth/change-username", {
        method: "POST",
        body: { current_password: password, username: username.trim() },
      });
      setUsername(result.username);
      setPassword("");
      onUpdated(result.username);
      setMessage({ text: result.detail, ok: true });
    } catch (error) {
      setMessage({ text: error.message, ok: false });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop">
      <section className="panel password-dialog" role="dialog" aria-modal="true" aria-labelledby="username-dialog-title">
        <h2 id="username-dialog-title">Change username</h2>
        <form onSubmit={submit}>
          <label>Current password
            <input type="password" autoComplete="current-password" autoFocus required value={password} onChange={(event) => setPassword(event.target.value)} />
          </label>
          <label>New username
            <input autoComplete="username" minLength={3} maxLength={60} required value={username} onChange={(event) => setUsername(event.target.value)} />
          </label>
          <Msg {...message} />
          <div className="row modal-actions">
            <button type="button" disabled={saving} onClick={onClose}>Cancel</button>
            <button className="primary" disabled={saving}>{saving ? "Saving…" : "Change username"}</button>
          </div>
        </form>
      </section>
    </div>
  );
}

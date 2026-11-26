import { useState } from "react";
import { api } from "./api.js";
import { Msg } from "./ui.jsx";

const EMPTY_FORM = { oldPassword: "", newPassword: "", confirmPassword: "" };

export default function ChangePasswordModal({ onClose }) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [message, setMessage] = useState({ text: "", ok: false });
  const [saving, setSaving] = useState(false);

  const update = (field) => (event) => setForm({ ...form, [field]: event.target.value });
  const submit = async (event) => {
    event.preventDefault();
    setMessage({ text: "", ok: false });
    if (form.newPassword !== form.confirmPassword) {
      setMessage({ text: "The new passwords do not match.", ok: false });
      return;
    }

    setSaving(true);
    try {
      const result = await api("/auth/change-password", {
        method: "POST",
        body: { old_password: form.oldPassword, new_password: form.newPassword },
      });
      setForm(EMPTY_FORM);
      setMessage({ text: result.detail, ok: true });
    } catch (error) {
      setMessage({ text: error.message, ok: false });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop">
      <section className="panel password-dialog" role="dialog" aria-modal="true" aria-labelledby="password-dialog-title">
        <h2 id="password-dialog-title">Change password</h2>
        <form onSubmit={submit}>
          <label>Current password
            <input type="password" autoComplete="current-password" autoFocus required value={form.oldPassword} onChange={update("oldPassword")} />
          </label>
          <label>New password
            <input type="password" autoComplete="new-password" minLength={6} required value={form.newPassword} onChange={update("newPassword")} />
          </label>
          <label>Confirm new password
            <input type="password" autoComplete="new-password" minLength={6} required value={form.confirmPassword} onChange={update("confirmPassword")} />
          </label>
          <Msg {...message} />
          <div className="row modal-actions">
            <button type="button" disabled={saving} onClick={onClose}>Cancel</button>
            <button className="primary" disabled={saving}>{saving ? "Saving…" : "Change password"}</button>
          </div>
        </form>
      </section>
    </div>
  );
}

import { useState } from "react";
import { api } from "./api.js";
import { Msg } from "./ui.jsx";

export default function ChangeProfileNameModal({ currentName, onClose, onUpdated }) {
  const [name, setName] = useState(currentName);
  const [message, setMessage] = useState({ text: "", ok: false });
  const [saving, setSaving] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setMessage({ text: "", ok: false });
    setSaving(true);
    try {
      const result = await api("/auth/change-name", {
        method: "POST",
        body: { name: name.trim() },
      });
      setName(result.name);
      onUpdated(result.name);
      setMessage({ text: result.detail, ok: true });
    } catch (error) {
      setMessage({ text: error.message, ok: false });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop">
      <section className="panel password-dialog" role="dialog" aria-modal="true" aria-labelledby="profile-name-dialog-title">
        <h2 id="profile-name-dialog-title">Edit profile name</h2>
        <form onSubmit={submit}>
          <label>Profile name
            <input autoComplete="name" maxLength={100} autoFocus required value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          <Msg {...message} />
          <div className="row modal-actions">
            <button type="button" disabled={saving} onClick={onClose}>Cancel</button>
            <button className="primary" disabled={saving}>{saving ? "Saving…" : "Save name"}</button>
          </div>
        </form>
      </section>
    </div>
  );
}

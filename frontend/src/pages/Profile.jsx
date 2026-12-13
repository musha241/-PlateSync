import { useRef, useState } from "react";
import { api } from "../api.js";
import { Msg } from "../ui.jsx";
import ChangePasswordModal from "../ChangePasswordModal.jsx";
import ChangeProfileNameModal from "../ChangeProfileNameModal.jsx";
import ChangeUsernameModal from "../ChangeUsernameModal.jsx";

export default function Profile({ user, onUserUpdate, onReset, resetting }) {
  const avatarInput = useRef(null);
  const [passwordModalOpen, setPasswordModalOpen] = useState(false);
  const [usernameModalOpen, setUsernameModalOpen] = useState(false);
  const [profileNameModalOpen, setProfileNameModalOpen] = useState(false);
  const [avatarSaving, setAvatarSaving] = useState(false);
  const [avatarMessage, setAvatarMessage] = useState({ text: "", ok: false });

  const saveAvatar = async (avatarData) => {
    setAvatarSaving(true);
    setAvatarMessage({ text: "", ok: false });
    try {
      const result = await api("/auth/change-avatar", {
        method: "POST",
        body: { avatar_data: avatarData },
      });
      onUserUpdate((current) => ({ ...current, avatar_url: result.avatar_url }));
      setAvatarMessage({ text: result.detail, ok: true });
    } catch (error) {
      setAvatarMessage({ text: error.message, ok: false });
    } finally {
      setAvatarSaving(false);
    }
  };

  const handleAvatarChange = (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
      setAvatarMessage({ text: "Choose a PNG, JPEG, or WebP image.", ok: false });
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setAvatarMessage({ text: "Choose an image smaller than 10 MB.", ok: false });
      return;
    }
    setAvatarSaving(true);
    setAvatarMessage({ text: "", ok: false });
    createImageBitmap(file).then(async (image) => {
      try {
        const scale = Math.min(1, 512 / Math.max(image.width, image.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(image.width * scale));
        canvas.height = Math.max(1, Math.round(image.height * scale));
        const context = canvas.getContext("2d");
        if (!context) throw new Error("Could not process the selected image.");
        context.drawImage(image, 0, 0, canvas.width, canvas.height);
        image.close();
        await saveAvatar(canvas.toDataURL("image/webp", 0.82));
      } catch (error) {
        image.close();
        setAvatarMessage({ text: error.message || "Could not process the selected image.", ok: false });
      } finally {
        setAvatarSaving(false);
      }
    }).catch(() => {
      setAvatarSaving(false);
      setAvatarMessage({ text: "Could not process the selected image.", ok: false });
    });
  };

  return (
    <>
      <section className="profile-page">
        <header className="profile-heading">
          <div className="profile-avatar">
            {user.avatar_url
              ? <img src={user.avatar_url} alt={`${user.name}'s profile`} />
              : <span aria-hidden="true">{(user.name || user.username).charAt(0).toUpperCase()}</span>}
          </div>
          <div>
            <p className="profile-eyebrow">ACCOUNT SETTINGS</p>
            <h2>{user.name}</h2>
            <p className="profile-subtitle">@{user.username} <span className="role-badge">{user.is_admin ? "Admin" : user.is_manager ? "App manager" : "Member"}</span></p>
            <div className="avatar-controls">
              <input ref={avatarInput} className="avatar-file-input" type="file" accept="image/png,image/jpeg,image/webp" onChange={handleAvatarChange} aria-label="Choose a profile picture" />
              <button type="button" className="avatar-button" disabled={avatarSaving} onClick={() => avatarInput.current?.click()}>
                {avatarSaving ? "Saving picture…" : user.avatar_url ? "Change picture" : "Add profile picture"}
              </button>
              {user.avatar_url && <button type="button" className="avatar-remove" disabled={avatarSaving} onClick={() => saveAvatar(null)}>Remove</button>}
            </div>
            <Msg {...avatarMessage} />
          </div>
        </header>

        <div className="profile-grid">
          <section className="panel profile-card">
            <div className="profile-card-heading">
              <div>
                <h3>Profile details</h3>
                <p className="hint">Your account identity and contact information.</p>
              </div>
              <span className="profile-symbol" aria-hidden="true">◉</span>
            </div>
            <dl className="profile-details">
              <div><dt>Display name</dt><dd>{user.name}</dd></div>
              <div><dt>Username</dt><dd>@{user.username}</dd></div>
              {user.email && <div><dt>Email</dt><dd>{user.email}</dd></div>}
              <div><dt>Account type</dt><dd>{user.is_admin ? "Administrator" : user.is_manager ? "App manager" : "Member"}</dd></div>
            </dl>
            <button className="profile-action profile-action-name" onClick={() => setProfileNameModalOpen(true)}>
              <span className="profile-action-icon" aria-hidden="true">Aa</span>
              <span className="profile-action-copy"><strong>Change display name</strong><small>Update how your name appears across PlateSync.</small></span>
            </button>
          </section>

          <section className="panel profile-card">
            <div className="profile-card-heading">
              <div>
                <h3>Security</h3>
                <p className="hint">Keep your account credentials up to date.</p>
              </div>
              <span className="profile-symbol" aria-hidden="true">⌑</span>
            </div>
            <div className="profile-actions">
              <button className="profile-action profile-action-username" onClick={() => setUsernameModalOpen(true)}>
                <span className="profile-action-icon" aria-hidden="true">@</span>
                <span className="profile-action-copy"><strong>Change username</strong><small>Update the username used to sign in.</small></span>
              </button>
              <button className="profile-action profile-action-password" onClick={() => setPasswordModalOpen(true)}>
                <span className="profile-action-icon" aria-hidden="true">●</span>
                <span className="profile-action-copy"><strong>Change password</strong><small>Choose a new password for your account.</small></span>
              </button>
            </div>
          </section>

          {user.is_admin && <section className="panel profile-card profile-admin-card">
            <div className="profile-card-heading">
              <div>
                <h3>Administrator tools</h3>
                <p className="hint">These controls affect data for the entire application.</p>
              </div>
              <span className="profile-symbol" aria-hidden="true">⚙</span>
            </div>
            <div className="profile-admin-action">
              <div>
                <strong>Reset all app data</strong>
                <p className="hint">Permanently remove app records and other login accounts. Your current admin login will be preserved.</p>
              </div>
              <button className="danger-button" disabled={resetting} onClick={onReset}>
                {resetting ? "Resetting…" : "Reset all app data"}
              </button>
            </div>
          </section>}
        </div>
      </section>

      {passwordModalOpen && <ChangePasswordModal onClose={() => setPasswordModalOpen(false)} />}
      {usernameModalOpen && <ChangeUsernameModal
        currentUsername={user.username}
        onClose={() => setUsernameModalOpen(false)}
        onUpdated={(username) => onUserUpdate((current) => ({ ...current, username }))}
      />}
      {profileNameModalOpen && <ChangeProfileNameModal
        currentName={user.name}
        onClose={() => setProfileNameModalOpen(false)}
        onUpdated={(name) => onUserUpdate((current) => ({ ...current, name }))}
      />}
    </>
  );
}

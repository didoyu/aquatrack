import { useState } from "react";
import { api } from "../api.js";

export default function ChangePasswordModal({ open, onClose }) {
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showOld, setShowOld] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  if (!open) return null;

  const resetAndClose = () => {
    setOldPassword("");
    setNewPassword("");
    setConfirmPassword("");
    setShowOld(false);
    setShowNew(false);
    setShowConfirm(false);
    setError("");
    setSuccess("");
    setBusy(false);
    onClose();
  };

  const mismatch = confirmPassword.length > 0 && newPassword !== confirmPassword;
  const sameAsCurrent = oldPassword.length > 0 && newPassword.length > 0 && oldPassword === newPassword;
  const canSubmit = !busy
    && oldPassword.length > 0
    && newPassword.length >= 12
    && confirmPassword === newPassword
    && !sameAsCurrent;

  const submit = async (event) => {
    event.preventDefault();
    if (!canSubmit) return;
    setError("");
    setSuccess("");
    setBusy(true);
    try {
      await api("/auth/change-password/", {
        method: "POST",
        body: { old_password: oldPassword, new_password: newPassword },
      });
      setOldPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setSuccess("Password updated successfully.");
    } catch (requestError) {
      setError(requestError.message || "Could not update password.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="cp-title">
      <div className="modal-card">
        <div className="card-title-row" style={{ marginBottom: 10 }}>
          <div>
            <h2 id="cp-title" style={{ marginBottom: 4 }}>Change password</h2>
            <p className="sub" style={{ marginBottom: 0 }}>Use a strong password of at least 12 characters.</p>
          </div>
          <button type="button" className="ghost" disabled={busy} onClick={resetAndClose}>Close</button>
        </div>

        <form className="modal-form" onSubmit={submit}>
          <label className="field-label">
            Current password
            <div className="password-field">
              <input
                type={showOld ? "text" : "password"}
                value={oldPassword}
                onChange={(event) => { setOldPassword(event.target.value); setError(""); setSuccess(""); }}
                placeholder="Enter current password"
                autoComplete="current-password"
                disabled={busy}
                required
              />
              <button type="button" className="password-toggle" onClick={() => setShowOld((v) => !v)}>
                {showOld ? "Hide" : "Show"}
              </button>
            </div>
          </label>

          <label className="field-label">
            <span className="field-label-row">
              <span>New password</span>
              <small className={newPassword.length >= 12 ? "ok-text" : "muted"}>{newPassword.length}/12+ chars</small>
            </span>
            <div className="password-field">
              <input
                type={showNew ? "text" : "password"}
                value={newPassword}
                onChange={(event) => { setNewPassword(event.target.value); setError(""); setSuccess(""); }}
                placeholder="At least 12 characters"
                autoComplete="new-password"
                disabled={busy}
                required
              />
              <button type="button" className="password-toggle" onClick={() => setShowNew((v) => !v)}>
                {showNew ? "Hide" : "Show"}
              </button>
            </div>
            {sameAsCurrent && <small className="err">New password must differ from current password.</small>}
          </label>

          <label className="field-label">
            Confirm new password
            <div className="password-field">
              <input
                type={showConfirm ? "text" : "password"}
                value={confirmPassword}
                onChange={(event) => { setConfirmPassword(event.target.value); setError(""); setSuccess(""); }}
                placeholder="Re-enter new password"
                autoComplete="new-password"
                disabled={busy}
                required
              />
              <button type="button" className="password-toggle" onClick={() => setShowConfirm((v) => !v)}>
                {showConfirm ? "Hide" : "Show"}
              </button>
            </div>
            {mismatch && <small className="err">Passwords do not match.</small>}
          </label>

          {error && <div className="err" role="alert">{error}</div>}
          {success && <div className="ok-text" role="status">{success}</div>}

          <div className="modal-actions">
            <button type="submit" disabled={!canSubmit}>{busy ? "Updating…" : "Update password"}</button>
            <button type="button" className="ghost" disabled={busy} onClick={resetAndClose}>Cancel</button>
          </div>
        </form>
      </div>
    </div>
  );
}

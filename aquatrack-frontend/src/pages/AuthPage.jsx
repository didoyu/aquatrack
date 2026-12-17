import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, auth } from "../api.js";

export default function AuthPage({ register = false }) {
  const navigate = useNavigate();
  const [form, setForm] = useState({
    email: "",
    password: "",
    first_name: "",
    last_name: "",
    household_name: "",
    zone: "",
    barangay: "",
    municipality: "",
    province: "",
  });
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const onChange = (key) => (event) => setForm({ ...form, [key]: event.target.value });
  const submit = async (event) => {
    event.preventDefault();
    setError("");
    try {
      auth.save(await api(register ? "/auth/register/" : "/auth/login/", {
        method: "POST",
        body: register ? form : { email: form.email, password: form.password },
      }));
      navigate("/");
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  return (
    <main className="auth-page">
      <div className="auth">
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
          <img className="brand-logo" src="/aquatrack-logo.png" alt="AquaTrack logo" />
          <h1 style={{ margin: 0 }}>Aqua<span style={{ color: "var(--ocean)" }}>Track</span></h1>
        </div>
        <p className="sub">Know your water use, catch leaks early, and see your bill before it arrives.</p>
        <form onSubmit={submit}>
          {register && (
            <>
              <label className="field-label">
                First name *
                <input placeholder="Juan" value={form.first_name} onChange={onChange("first_name")} required />
              </label>
              <label className="field-label">
                Last name *
                <input placeholder="Dela Cruz" value={form.last_name} onChange={onChange("last_name")} required />
              </label>
              <label className="field-label">
                Household name
                <input placeholder="My Home" value={form.household_name} onChange={onChange("household_name")} />
              </label>
              <label className="field-label">
                Zone
                <input placeholder="Zone / Purok" value={form.zone} onChange={onChange("zone")} autoComplete="address-level3" />
              </label>
              <label className="field-label">
                Barangay
                <input placeholder="Barangay" value={form.barangay} onChange={onChange("barangay")} />
              </label>
              <label className="field-label">
                Municipality / City
                <input placeholder="City / Town" value={form.municipality} onChange={onChange("municipality")} autoComplete="address-level2" />
              </label>
              <label className="field-label">
                Province
                <input placeholder="Province" value={form.province} onChange={onChange("province")} autoComplete="address-level1" />
              </label>
            </>
          )}
          <label className="field-label">
            Email address{register ? " *" : ""}
            <input type="email" placeholder="you@example.com" value={form.email} onChange={onChange("email")} required />
          </label>
          <label className="field-label">
            <span className="field-label-row">
              <span>Password{register ? " *" : ""}</span>
              {register && (
                <small className={form.password.length >= 12 ? "ok-text" : "muted"}>
                  {form.password.length}/12+ chars
                </small>
              )}
            </span>
            <div className="password-field">
              <input
                type={showPassword ? "text" : "password"}
                placeholder={register ? "At least 12 characters" : "Enter your password"}
                value={form.password}
                onChange={onChange("password")}
                required
                autoComplete={register ? "new-password" : "current-password"}
              />
              <button
                type="button"
                className="password-toggle"
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((visible) => !visible)}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </div>
          </label>
          {error && <div className="err" role="alert">{error}</div>}
          <button type="submit">{register ? "Create account" : "Sign in"}</button>
        </form>
        <div className="auth-mode-footer">
          <small className="muted">{register ? "Already have an account?" : "New to AquaTrack?"}</small>
          <div className="tabs" role="tablist">
            <button type="button" className={!register ? "on" : ""} onClick={() => navigate("/login")}>Sign in</button>
            <button type="button" className={register ? "on" : ""} onClick={() => navigate("/register")}>Create account</button>
          </div>
        </div>
      </div>
    </main>
  );
}

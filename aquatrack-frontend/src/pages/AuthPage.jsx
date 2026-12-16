import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, auth } from "../api.js";

export default function AuthPage({ register = false }) {
  const navigate = useNavigate();
  const [form, setForm] = useState({ email: "", password: "", first_name: "", last_name: "", household_name: "", zone: "", barangay: "", municipality: "", province: "" });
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

  return <main className="auth-page"><div className="auth">
    <h1>Aqua<span style={{ color: "var(--ocean)" }}>Track</span></h1>
    <p className="sub">Know your water use, catch leaks early, and see your bill before it arrives.</p>
    <form onSubmit={submit}>
      {register && <>
        <input placeholder="First name" value={form.first_name} onChange={onChange("first_name")} required />
        <input placeholder="Last name" value={form.last_name} onChange={onChange("last_name")} required />
        <input placeholder="Household name (e.g. Cailing Home)" value={form.household_name} onChange={onChange("household_name")} />
        <input placeholder="Zone" value={form.zone} onChange={onChange("zone")} autoComplete="address-level3" />
        <input placeholder="Barangay" value={form.barangay} onChange={onChange("barangay")} />
        <input placeholder="Municipality / City" value={form.municipality} onChange={onChange("municipality")} autoComplete="address-level2" />
        <input placeholder="Province" value={form.province} onChange={onChange("province")} autoComplete="address-level1" />
      </>}
      <input type="email" placeholder="Email" value={form.email} onChange={onChange("email")} required />
      <div className="password-field">
        <input type={showPassword ? "text" : "password"} placeholder={register ? "Password (12+ characters)" : "Password"} value={form.password} onChange={onChange("password")} required autoComplete={register ? "new-password" : "current-password"} />
        <button type="button" className="password-toggle" aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword} onClick={() => setShowPassword((visible) => !visible)}>{showPassword ? "Hide" : "Show"}</button>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      <button>{register ? "Create account" : "Log in"}</button>
    </form>
    <p>{register ? <a href="/login">Already registered? Log in</a> : <a href="/register">New here? Create an account</a>}</p>
  </div></main>;
}
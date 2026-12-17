import { useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, auth } from "../api.js";
import useLoad from "../hooks/useLoad.js";
import { readTheme, saveTheme } from "../utils/theme.js";
import ChangePasswordModal from "./ChangePasswordModal.jsx";

export default function Layout({ children }) {
  const navigate = useNavigate();
  const location = useLocation();
  const user = auth.user();
  const [theme, setTheme] = useState(() => readTheme());
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);
  const unread = useLoad(() => api("/alerts/unread-count/"), [], 15000).data?.unread;
  const links = [
    ["/", user?.is_superuser ? "Dashboard" : "Home"],
    ["/usage", "Usage history"],
    ["/anomalies", "Leak detection"],
    ["/billing", "Billing"],
    ["/alerts", `Alerts${unread ? ` (${unread})` : ""}`],
  ];
  if (user?.is_superuser === true) links.push(["/admin", "Devices & logs"]);

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [location.pathname]);

  const toggleDarkMode = () => {
    const next = { ...theme, darkMode: !theme.darkMode };
    setTheme(next);
    saveTheme(next);
  };

  const toggleChristmasMode = () => {
    const next = { ...theme, christmasMode: !theme.christmasMode };
    setTheme(next);
    saveTheme(next);
  };

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">
          <img className="brand-logo" src="/aquatrack-logo.png" alt="" aria-hidden="true" />
          <span className="brand-name">
            <span className="brand-aqua">Aqua</span>
            <span className="brand-track">Track</span>
          </span>
        </div>
        <div className="nav-label">Water overview</div>
        <nav className="nav-links" aria-label="Main navigation">
          {links.map(([to, label]) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) => (isActive ? "active" : "")}
              onClick={() => window.scrollTo({ top: 0, behavior: "auto" })}
            >
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="side-controls">
          <button type="button" className="side-toggle" onClick={toggleDarkMode}>
            <span>Dark mode</span>
            <span className={`toggle-pill ${theme.darkMode ? "on" : ""}`}>{theme.darkMode ? "ON" : "OFF"}</span>
          </button>
          <button type="button" className="side-toggle" onClick={toggleChristmasMode}>
            <span>Christmas theme</span>
            <span className={`toggle-pill ${theme.christmasMode ? "on" : ""}`}>{theme.christmasMode ? "ON" : "OFF"}</span>
          </button>
        </div>
        <div className="who">
          <strong>{user?.first_name} {user?.last_name}</strong>
          <span className="email">{user?.email}</span>
          <div className="who-actions">
            <button type="button" className="ghost" onClick={() => setChangePasswordOpen(true)}>Change password</button>
            <button type="button" className="ghost" onClick={() => { auth.clear(); navigate("/login"); }}>Log out</button>
          </div>
        </div>
      </aside>
      <main><div className="page-content">{children}</div></main>
      <ChangePasswordModal open={changePasswordOpen} onClose={() => setChangePasswordOpen(false)} />
    </div>
  );
}

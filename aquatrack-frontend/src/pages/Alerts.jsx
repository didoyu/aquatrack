import { useState } from "react";
import { api, auth } from "../api.js";
import PageBreadcrumb from "../components/PageBreadcrumb.jsx";
import useHousehold from "../hooks/useHousehold.js";
import useLoad from "../hooks/useLoad.js";
import { when } from "../utils/format.js";

export default function Alerts() {
  const isAdmin = auth.user()?.is_superuser === true;
  const household = useHousehold();
  const [adminScope, setAdminScope] = useState("all");
  const filterByHousehold = !isAdmin || adminScope === "selected";
  const { data, reload } = useLoad(
    () => {
      if (filterByHousehold && !household) return Promise.resolve(null);
      const url = filterByHousehold && household ? `/alerts/?household=${household.id}` : "/alerts/";
      return api(url);
    },
    [household?.id, filterByHousehold],
    15000,
  );

  return (
    <>
      <PageBreadcrumb section="ALERTS" />
      <h1>Alerts</h1>
      <p className="sub">
        {isAdmin && adminScope === "all"
          ? "Leak warnings and device notices across all monitored households."
          : "Leak warnings and device notices."}
      </p>
      {isAdmin && (
        <div className="tabs" role="tablist">
          <button type="button" className={adminScope === "all" ? "on" : ""} onClick={() => setAdminScope("all")}>
            All households
          </button>
          <button
            type="button"
            className={adminScope === "selected" ? "on" : ""}
            disabled={!household}
            onClick={() => setAdminScope("selected")}
          >
            {household?.name || "Selected household"}
          </button>
        </div>
      )}
      {data?.results?.length === 0 && <p className="muted">No alerts yet.</p>}
      {data?.results?.map((alert) => (
        <div className="card" key={alert.id} style={{ marginBottom: 10, opacity: alert.is_read ? 0.65 : 1 }}>
          {isAdmin && (alert.household_name || alert.household) && (
            <div className="house-badge">
              <span>{alert.household_name || `Household #${alert.household}`}</span>
              {alert.household_owner && <span>· {alert.household_owner}</span>}
            </div>
          )}
          <div>
            <span className={`badge ${alert.severity}`}>{alert.severity}</span>{" "}
            <b style={{ textTransform: "capitalize" }}>{alert.alert_type.replaceAll("_", " ")}</b>{" "}
            <span className="muted">{when(alert.sent_at)}</span>
          </div>
          <p style={{ marginTop: 8 }}>{alert.message}</p>
          {!alert.is_read && (
            <button
              type="button"
              className="ghost"
              onClick={() => api(`/alerts/${alert.id}/read/`, { method: "POST" }).then(reload)}
            >
              Mark as read
            </button>
          )}
        </div>
      ))}
    </>
  );
}

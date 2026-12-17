import { useState } from "react";
import { api, auth } from "../api.js";
import PageBreadcrumb from "../components/PageBreadcrumb.jsx";
import useHousehold from "../hooks/useHousehold.js";
import useLoad from "../hooks/useLoad.js";
import { fmt, when } from "../utils/format.js";

export default function Anomalies() {
  const isAdmin = auth.user()?.is_superuser === true;
  const household = useHousehold();
  const [adminScope, setAdminScope] = useState("all");
  const filterByHousehold = !isAdmin || adminScope === "selected";
  const { data, reload, error } = useLoad(
    () => {
      if (filterByHousehold && !household) return Promise.resolve(null);
      const url = filterByHousehold && household ? `/leaks/?household=${household.id}` : "/leaks/";
      return api(url);
    },
    [household?.id, filterByHousehold],
  );
  const act = (id, action) => api(`/leaks/${id}/${action}/`, { method: "POST", body: {} }).then(reload);
  const names = ["Monitoring", "Stage 1 warning", "Stage 2 critical"];

  return (
    <>
      <PageBreadcrumb section="LEAKS" />
      <h1>Leak Detection</h1>
      <p className="sub">
        {isAdmin && adminScope === "all"
          ? "Stage 1 and Stage 2 anomalies across all monitored households."
          : "Stage 1 alerts after 24 hours of abnormal flow. Stage 2 after 48 hours."}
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
      {error && <p className="err">{error}</p>}
      {data?.results?.length === 0 && <p className="muted">No anomalies recorded. Good news.</p>}
      {data?.results?.map((leak) => (
        <div className="card" key={leak.id} style={{ marginBottom: 14 }}>
          {isAdmin && (leak.household_name || leak.household) && (
            <div className="house-badge">
              <span>{leak.household_name || `Household #${leak.household}`}</span>
              {leak.household_owner && <span>· {leak.household_owner}</span>}
            </div>
          )}
          <h2>
            <span className={`badge s${leak.stage}`}>{names[leak.stage]}</span> {leak.classification}{" "}
            <span className="muted">· {leak.status.replaceAll("_", " ")}</span>
          </h2>
          <p>
            Detected {when(leak.detected_at)} · lasted {fmt(leak.duration_hours, 1)} h · flow {fmt(leak.avg_flow_rate, 2)} L/min · pressure {fmt(leak.avg_pressure)} PSI
          </p>
          {leak.recommended_steps && (
            <>
              <b>{leak.recommended_steps.message}</b>
              <ol className="check">
                {leak.recommended_steps.checklist.map((step) => (
                  <li key={step.priority}><b>{step.item}:</b> {step.how}</li>
                ))}
              </ol>
            </>
          )}
          {!leak.resolved_at && (
            <p style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              <button type="button" onClick={() => act(leak.id, "inspect")}>Mark as inspected</button>
              <button type="button" className="ghost" onClick={() => act(leak.id, "false-alarm")}>False alarm</button>
              <button type="button" className="ghost" onClick={() => act(leak.id, "resolve")}>Mark fixed</button>
            </p>
          )}
        </div>
      ))}
    </>
  );
}

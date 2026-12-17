import { NavLink, useNavigate } from "react-router-dom";
import { api } from "../api.js";
import BarChart from "./BarChart.jsx";
import PageBreadcrumb from "./PageBreadcrumb.jsx";
import useLoad from "../hooks/useLoad.js";
import { fmt, monthYear, peso, when } from "../utils/format.js";

export default function HouseholdDashboard({ household, adminView = false }) {
  const navigate = useNavigate();
  const { data, error, loading } = useLoad(
    () => api(`/households/${household.id}/dashboard/`),
    [household.id],
    3000,
  );
  const monthlyMetrics = useLoad(
    () => api(`/households/${household.id}/monthly-metrics/`),
    [household.id],
    30000,
  );

  if (error) return <p className="err" role="alert">{error}</p>;
  if (loading || !data) return <p className="muted">Loading household dashboard…</p>;

  const leak = data.active_leak;
  const metricItems = (field) => (monthlyMetrics.data || [])
    .filter((metric) => metric[field] != null)
    .map((metric) => ({
      key: metric.month.slice(0, 7),
      label: monthYear(metric.month),
      value: metric[field],
    }));
  const openMetric = (metric) => (item) => navigate(`/usage?month=${item.key}&metric=${metric}`);
  const Heading = adminView ? "h2" : "h1";

  return <>
    <header className="page-heading">
      <div>
        {!adminView && <PageBreadcrumb section="HOME" />}
        <Heading>{data.household.name}</Heading>
        <p className="sub">Sensor readings and consumption at a glance. Last reading: {when(data.last_reading_at)}</p>
      </div>
      <span className="live-chip"><i /> Sensor overview</span>
    </header>
    {leak && leak.stage > 0
      ? <div className={`banner s${leak.stage}`}>
        <span>{leak.stage === 2 ? "Critical: abnormal flow for" : "Possible leak: abnormal flow for"} {fmt(leak.duration_hours, 0)} hours.</span>
        {!adminView && <NavLink to="/anomalies">See what to do</NavLink>}
      </div>
      : <div className="banner s0"><span>{leak ? "Unusual flow detected. We are monitoring it." : "No leaks detected. Your water use looks normal."}</span></div>}
    <div className="grid">
      <div className="card hero stat"><small>Flow rate now</small><b>{fmt(data.current_flow_rate, 2)} L/min</b></div>
      <div className="card stat"><small>Pipe pressure</small><b>{fmt(data.current_pressure)} PSI</b></div>
      <div className="card stat"><small>Used today</small><b>{fmt(data.today_consumption_liters, 0)} L</b></div>
      <div className="card stat"><small>Highest day this month</small><b>{fmt(data.max_daily_consumption_liters, 0)} L</b></div>
      <div className="card stat"><small>Average per hour today</small><b>{fmt(data.average_hourly_usage_liters, 1)} L</b></div>
      <div className="card stat">
        <small>Current bill to date</small>
        <b>{peso(data.current_bill)}</b>
        <small>Usage: {fmt(data.month_to_date_consumption_cubic_meters, 2)} / {fmt(data.minimum_charge_volume_cubic_meters, 0)} cu.m{data.month_to_date_consumption_cubic_meters <= data.minimum_charge_volume_cubic_meters ? " - minimum charge applies" : ""}</small>
      </div>
      <div className="card stat">
        <small>Projected bill this month</small>
        <b>{peso(data.projected_bill)}</b>
        <small>Projected use: {fmt(data.projected_consumption_cubic_meters, 2)} / {fmt(data.minimum_charge_volume_cubic_meters, 0)} cu.m{data.projected_consumption_cubic_meters <= data.minimum_charge_volume_cubic_meters ? " - minimum charge applies" : ""}</small>
      </div>
    </div>
    <div className="card-title-row">
      <h2>Monthly comparisons</h2>
      {!adminView && <NavLink to="/usage">View usage history</NavLink>}
    </div>
    {monthlyMetrics.error
      ? <p className="err" role="alert">{monthlyMetrics.error}</p>
      : monthlyMetrics.loading
        ? <p className="muted">Loading monthly totals…</p>
        : <div className="metric-grid">
          <div className="card"><h2>Total water consumption (L)</h2><p className="sub">{adminView ? "Monthly totals for this household." : "Select a month for daily and hourly details."}</p><BarChart items={metricItems("total_consumption_liters")} digits={0} onItemClick={adminView ? undefined : openMetric("consumption")} /></div>
          <div className="card"><h2>Average flow rate (L/min)</h2><p className="sub">{adminView ? "Monthly averages for this household." : "Select a month for daily and hourly details."}</p><BarChart items={metricItems("average_flow_rate_lpm")} digits={2} onItemClick={adminView ? undefined : openMetric("flow")} /></div>
          <div className="card"><h2>Average pipe pressure (PSI)</h2><p className="sub">{adminView ? "Monthly averages for this household." : "Select a month for daily and hourly details."}</p><BarChart items={metricItems("average_pressure_psi")} digits={1} emptyMessage="No pressure readings recorded for these months." onItemClick={adminView ? undefined : openMetric("pressure")} /></div>
          <div className="card"><h2>Actual monthly bill (₱)</h2><p className="sub">{adminView ? "Actual monthly bills for this household." : "Select a month for daily and hourly bill breakdowns."}</p><BarChart items={metricItems("estimated_bill_php")} digits={2} onItemClick={adminView ? undefined : openMetric("billing")} /></div>
        </div>}
    <div className="card">
      <h2>Sensor units</h2>
      {data.devices.length
        ? <div className="device-list">{data.devices.map((device) => <div className="device-row" key={device.id}>
          <div className="device-meta">
            <strong>{device.name}</strong>
            <small>Last seen {when(device.last_seen)}</small>
            {device.sensors?.length > 0 && <div className="device-sensors">{device.sensors.map((sensor) => <span className={`badge ${sensor.connection_status}`} key={sensor.id}>{sensor.sensor_type}: {sensor.connection_status.replace(/_/g, " ")}</span>)}</div>}
          </div>
          <span className={`badge ${device.status}`}>{device.status}</span>
        </div>)}</div>
        : <p className="muted">No device registered yet.</p>}
      <p className="muted sensor-health-note">Sensor online means fresh telemetry is arriving, not that wiring is proven healthy. Flow pulses require water movement, and an in-range pressure voltage alone cannot confirm the pressure sensor is connected.</p>
    </div>
  </>;
}

import { api } from "../api.js";
import PageBreadcrumb from "../components/PageBreadcrumb.jsx";
import useLoad from "../hooks/useLoad.js";
import { fmt, when } from "../utils/format.js";

const uptimeLabel = (seconds) => {
  if (seconds == null) return "-";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return `${days ? `${days}d ` : ""}${hours}h ${minutes}m`;
};

export default function Admin() {
  const devices = useLoad(() => api("/devices/"), [], 5000);
  const logs = useLoad(() => api("/logs/?page_size=20"), [], 5000);

  return <>
    <PageBreadcrumb section="ADMIN · DEVICES" />
    <h1>Devices &amp; Logs</h1>
    <p className="sub">Review ESP32 connectivity, sensor status, live diagnostics, and system events. Select a household user from Dashboard to view their water usage and readings.</p>
    <div className="card">
      <div className="card-title-row"><h2>Devices</h2><span className="muted">Live diagnostics refresh every 5 seconds</span></div>
      <p className="sub">Register and manage sensor devices in Django admin; device API keys are shown only once.</p>
      <table>
        <thead><tr><th>Name</th><th>Status</th><th>Sensors</th><th>Latest diagnostics</th><th>Last seen</th><th>Firmware</th></tr></thead>
        <tbody>{devices.data?.results?.map((device) => {
          const telemetry = device.latest_telemetry;
          return <tr key={device.id}>
            <td>{device.device_name}</td>
            <td><span className={`badge ${device.status}`}>{device.status}</span></td>
            <td>{device.sensors?.map((sensor) => <span className={`badge ${sensor.connection_status}`} key={sensor.id} style={{ marginRight: 5 }}>{sensor.sensor_type}: {sensor.connection_status.replace(/_/g, " ")}</span>)}</td>
            <td>{telemetry
              ? <><div>Pressure: {fmt(telemetry.pressure_level, 1)} PSI · Sensor output: {fmt(telemetry.pressure_sensor_voltage_v, 3)} V · ADC pin: {fmt(telemetry.pressure_pin_voltage_v, 3)} V</div><div>Flow: {fmt(telemetry.flow_rate, 2)} L/min · Pulses: {telemetry.flow_pulse_count ?? "-"} / {telemetry.sampling_interval}s · Wi-Fi: {telemetry.wifi_rssi_dbm == null ? "-" : `${telemetry.wifi_rssi_dbm} dBm`} · Uptime: {uptimeLabel(telemetry.uptime_seconds)}</div><small className="muted">Sampled {when(telemetry.timestamp)}</small></>
              : "No readings received yet"}</td>
            <td>{when(device.last_seen)}</td>
            <td>{device.firmware_version || "-"}</td>
          </tr>;
        })}</tbody>
      </table>
      <p className="sub">Sensor online means fresh telemetry is arriving, not that wiring is proven healthy. Test flow with water running; an in-range pressure voltage alone does not prove the sensor is connected. Values are from the latest sample, not a live meter read.</p>
    </div>
    <div className="card" style={{ marginTop: 16 }}>
      <div className="card-title-row"><h2>System logs</h2><span className="muted">Refreshes every 5 seconds</span></div>
      <table><tbody>{logs.data?.results?.map((log) => <tr key={log.id}>
        <td>{when(log.created_at)}</td>
        <td><span className={`badge ${log.level}`}>{log.level}</span></td>
        <td>{log.message}</td>
      </tr>)}</tbody></table>
    </div>
  </>;
}

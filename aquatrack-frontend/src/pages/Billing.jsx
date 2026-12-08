import { api } from "../api.js";
import BarChart from "../components/BarChart.jsx";
import useHousehold from "../hooks/useHousehold.js";
import useLoad from "../hooks/useLoad.js";
import { fmt, peso } from "../utils/format.js";

export default function Billing() {
  const household = useHousehold();
  const { data: forecast, error } = useLoad(() => (household ? api(`/billing/forecast/?household=${household.id}`) : Promise.resolve(null)), [household?.id], 30000);
  if (error) return <p className="err">{error}</p>;
  if (!forecast) return <p className="muted">Calculating…</p>;

  return <><h1>Current bill &amp; forecast</h1><p className="sub">Based on the COWD tiered residential rate ({forecast.schedule}).</p>
    <div className="grid"><div className="card hero stat"><small>Current bill to date</small><b>{peso(forecast.current_bill)}</b></div>
      <div className="card stat"><small>Projected bill at month end</small><b>{peso(forecast.predicted_bill)}</b><small>Projected use: {fmt(forecast.predicted_consumption, 2)} / {fmt(forecast.minimum_charge_volume, 0)} cu.m{forecast.predicted_consumption <= forecast.minimum_charge_volume ? " - minimum charge applies" : ""}</small></div>
      <div className="card stat"><small>Used so far</small><b>{fmt(forecast.consumed_to_date, 2)} cu.m</b></div>
      <div className="card stat"><small>Projected for the month</small><b>{fmt(forecast.predicted_consumption, 2)} cu.m</b></div>
      <div className="card stat"><small>Cost per cubic meter</small><b>{peso(forecast.cost_per_cubic_meter)}</b></div></div>
    <div className="card"><h2>Monthly usage (cu.m)</h2><BarChart items={forecast.monthly_usage.map((month) => ({ label: month.month.slice(5, 7), value: month.cubic_meters }))} /></div>
    <div className="card" style={{ marginTop: 16 }}><h2>Current bill to date breakdown</h2><table><tbody>{forecast.current_bill_breakdown.map((item) => <tr key={item.label}><td>{item.label}</td><td>{fmt(item.cubic_meters, 2)} cu.m</td><td>{item.rate ? `${peso(item.rate)}/cu.m` : ""}</td><td>{peso(item.amount)}</td></tr>)}</tbody></table></div>
    <div className="card" style={{ marginTop: 16 }}><h2>Projected bill breakdown</h2><table><tbody>{forecast.breakdown.map((item) => <tr key={item.label}><td>{item.label}</td><td>{fmt(item.cubic_meters, 2)} cu.m</td><td>{item.rate ? `${peso(item.rate)}/cu.m` : ""}</td><td>{peso(item.amount)}</td></tr>)}</tbody></table></div>
    {forecast.pressure_signal?.possible_leak && <div className="banner s1"><span>Pressure is {forecast.pressure_signal.drop_percent}% below its recent baseline. Possible leak risk; the projected bill uses measured water volume.</span></div>}
    <p className="sub">The month-end estimate projects recent water-volume usage through the rest of this month. Pressure drops flag possible leak risk but do not directly change the COWD tariff. The final COWD invoice may differ.</p>
  </>;
}
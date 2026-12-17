import { useState } from "react";
import { api, auth } from "../api.js";
import BarChart from "../components/BarChart.jsx";
import PageBreadcrumb from "../components/PageBreadcrumb.jsx";
import useHousehold from "../hooks/useHousehold.js";
import useLoad from "../hooks/useLoad.js";
import { fmt, peso } from "../utils/format.js";

function parseNonNegative(raw) {
  const cleaned = String(raw || "").trim().replace(/,/g, "");
  if (!cleaned) return null;
  const value = Number(cleaned);
  if (!Number.isFinite(value) || value < 0) return Number.NaN;
  return value;
}

function draftFromSchedule(schedule) {
  return {
    scheduleId: schedule.id,
    name: schedule.name,
    minimumVolume: String(schedule.minimum_volume),
    minimumCharge: String(schedule.minimum_charge),
    tiers: (schedule.tiers || []).map((tier) => ({
      lower_bound: String(tier.lower_bound),
      upper_bound: tier.upper_bound == null ? "" : String(tier.upper_bound),
      rate_per_cubic_meter: String(tier.rate_per_cubic_meter),
    })),
  };
}

function AdminRateEditor({ onSaved }) {
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [draft, setDraft] = useState(null);
  const [rateError, setRateError] = useState("");
  const [rateSuccess, setRateSuccess] = useState("");

  const toggle = async () => {
    const next = !expanded;
    setExpanded(next);
    setRateError("");
    setRateSuccess("");
    if (next && !draft) {
      setLoading(true);
      try {
        const schedule = await api("/billing/rates/");
        setDraft(draftFromSchedule(schedule));
      } catch (requestError) {
        setRateError(requestError.message || "Could not load COWD tariff schedule.");
      } finally {
        setLoading(false);
      }
    }
  };

  const saveRates = async (event) => {
    event.preventDefault();
    if (!draft) return;
    setRateError("");
    setRateSuccess("");
    if (!draft.name.trim()) {
      setRateError("Enter a tariff schedule name.");
      return;
    }
    const minVol = Number(draft.minimumVolume);
    const minChg = Number(draft.minimumCharge);
    if (!Number.isFinite(minVol) || minVol < 0 || !Number.isFinite(minChg) || minChg < 0) {
      setRateError("Minimum volume and minimum charge must be valid non-negative numbers.");
      return;
    }
    for (const tier of draft.tiers) {
      const rate = Number(tier.rate_per_cubic_meter);
      if (!Number.isFinite(rate) || rate < 0) {
        setRateError("Every tier rate must be a valid non-negative number.");
        return;
      }
    }
    setSaving(true);
    try {
      const updated = await api("/billing/rates/", {
        method: "PUT",
        body: {
          name: draft.name.trim(),
          minimum_volume: minVol,
          minimum_charge: minChg,
          tiers: draft.tiers.map((tier) => ({
            lower_bound: Number(tier.lower_bound),
            upper_bound: tier.upper_bound.trim() ? Number(tier.upper_bound) : null,
            rate_per_cubic_meter: Number(tier.rate_per_cubic_meter),
          })),
        },
      });
      setDraft(draftFromSchedule(updated));
      setRateSuccess(`Saved ${updated.name} (min ${peso(updated.minimum_charge)}). All household bills updated.`);
      if (onSaved) onSaved();
    } catch (requestError) {
      setRateError(requestError.message || "Could not save COWD rates.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="card-title-row">
        <div>
          <small className="muted" style={{ letterSpacing: "0.08em", fontWeight: 700 }}>ADMIN · TARIFF MANAGEMENT</small>
          <h2 style={{ marginTop: 4 }}>Update COWD Rates</h2>
          <p className="sub" style={{ marginBottom: 0 }}>
            Adjust minimum charge or commodity tier prices whenever COWD updates its tariff.
          </p>
        </div>
        <button type="button" className="ghost" onClick={toggle}>
          {expanded ? "Hide editor" : "Edit COWD rates"}
        </button>
      </div>

      {expanded && (
        <div style={{ marginTop: 14, borderTop: "1px solid var(--line)", paddingTop: 14 }}>
          {loading ? (
            <p className="muted">Loading active COWD schedule…</p>
          ) : !draft ? (
            <p className="err">{rateError || "Could not load COWD tariff schedule."}</p>
          ) : (
            <form onSubmit={saveRates}>
              <div className="calc-grid">
                <label className="field-label">
                  Tariff schedule name
                  <input
                    type="text"
                    value={draft.name}
                    onChange={(event) => { setDraft({ ...draft, name: event.target.value }); setRateError(""); setRateSuccess(""); }}
                    required
                  />
                </label>
                <label className="field-label">
                  Minimum volume (cu.m)
                  <input
                    type="number"
                    step="any"
                    min="0"
                    value={draft.minimumVolume}
                    onChange={(event) => { setDraft({ ...draft, minimumVolume: event.target.value }); setRateError(""); setRateSuccess(""); }}
                    required
                  />
                </label>
                <label className="field-label">
                  Minimum charge (₱)
                  <input
                    type="number"
                    step="any"
                    min="0"
                    value={draft.minimumCharge}
                    onChange={(event) => { setDraft({ ...draft, minimumCharge: event.target.value }); setRateError(""); setRateSuccess(""); }}
                    required
                  />
                </label>
              </div>

              <div style={{ marginTop: 14 }}>
                <small className="muted" style={{ letterSpacing: "0.08em", fontWeight: 700 }}>COMMODITY TIER RATES (₱ / cu.m)</small>
                <table style={{ marginTop: 8 }}>
                  <tbody>
                    {draft.tiers.map((tier, index) => {
                      const rangeLabel = tier.upper_bound
                        ? `${Number(tier.lower_bound) + 1}–${Number(tier.upper_bound)} cu.m`
                        : `${Number(tier.lower_bound)}+ cu.m`;
                      return (
                        <tr key={`${tier.lower_bound}-${index}`}>
                          <td>{rangeLabel}</td>
                          <td style={{ width: 160 }}>
                            <input
                              type="number"
                              step="any"
                              min="0"
                              value={tier.rate_per_cubic_meter}
                              onChange={(event) => {
                                const value = event.target.value;
                                setDraft((current) => ({
                                  ...current,
                                  tiers: current.tiers.map((item, idx) =>
                                    idx === index ? { ...item, rate_per_cubic_meter: value } : item,
                                  ),
                                }));
                                setRateError("");
                                setRateSuccess("");
                              }}
                              required
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {rateError && <p className="err" role="alert" style={{ marginTop: 10 }}>{rateError}</p>}
              {rateSuccess && <div className="banner s0" style={{ marginTop: 10 }}><span>{rateSuccess}</span></div>}

              <div style={{ marginTop: 12 }}>
                <button type="submit" disabled={saving}>
                  {saving ? "Saving rates…" : "Save COWD rates"}
                </button>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}

export default function Billing() {
  const household = useHousehold();
  const isAdmin = auth.user()?.is_superuser === true;
  const { data: forecast, error, reload } = useLoad(
    () => (household ? api(`/billing/forecast/?household=${household.id}`) : Promise.resolve(null)),
    [household?.id],
    30000,
  );

  const [unit, setUnit] = useState("cum");
  const [usageInput, setUsageInput] = useState("");
  const [actualBillInput, setActualBillInput] = useState("");
  const [rateIncreaseInput, setRateIncreaseInput] = useState("");
  const [calcBusy, setCalcBusy] = useState(false);
  const [calcError, setCalcError] = useState("");
  const [calcResult, setCalcResult] = useState(null);
  const [calculatedAt, setCalculatedAt] = useState("");

  if (error) return <p className="err">{error}</p>;
  if (!forecast) return <p className="muted">Calculating…</p>;

  const switchUnit = (nextUnit) => {
    if (nextUnit === unit) return;
    const current = parseNonNegative(usageInput);
    if (current !== null && !Number.isNaN(current)) {
      setUsageInput(nextUnit === "liters" ? String(Math.round(current * 1000)) : (current / 1000).toFixed(3));
    }
    setUnit(nextUnit);
  };

  const fillFromDevice = () => {
    setCalcError("");
    setUsageInput(
      unit === "cum"
        ? Number(forecast.consumed_to_date).toFixed(3)
        : String(Math.round(Number(forecast.consumed_to_date) * 1000)),
    );
  };

  const calculate = async (event) => {
    event.preventDefault();
    setCalcError("");
    const parsedUsage = parseNonNegative(usageInput);
    if (parsedUsage === null || Number.isNaN(parsedUsage)) {
      setCalcError(`Enter a valid ${unit === "cum" ? "cubic meter (cu.m)" : "liter (L)"} amount.`);
      return;
    }
    const parsedActual = parseNonNegative(actualBillInput);
    if (Number.isNaN(parsedActual)) {
      setCalcError("Actual COWD bill must be a valid non-negative number.");
      return;
    }
    const parsedIncrease = parseNonNegative(rateIncreaseInput);
    if (Number.isNaN(parsedIncrease) || (parsedIncrease !== null && parsedIncrease > 500)) {
      setCalcError("Rate increase (%) must be between 0 and 500.");
      return;
    }
    const cubicMeters = unit === "liters" ? parsedUsage / 1000 : parsedUsage;
    setCalcBusy(true);
    try {
      const data = await api(`/billing/calculate/?cubic_meters=${encodeURIComponent(cubicMeters.toFixed(4))}`);
      setCalcResult(data);
      setCalculatedAt(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
    } catch (requestError) {
      setCalcError(requestError.message || "Could not calculate COWD bill.");
    } finally {
      setCalcBusy(false);
    }
  };

  const parsedActual = parseNonNegative(actualBillInput);
  const validActual = parsedActual !== null && !Number.isNaN(parsedActual) ? parsedActual : null;
  const parsedIncrease = parseNonNegative(rateIncreaseInput);
  const increasePct = parsedIncrease !== null && !Number.isNaN(parsedIncrease) ? parsedIncrease : 0;

  const baseTotal = calcResult ? Number(calcResult.total) : null;
  const adjustedTotal = baseTotal !== null ? baseTotal * (1 + increasePct / 100) : null;
  const diffVsDevice = adjustedTotal !== null ? adjustedTotal - Number(forecast.current_bill) : null;
  const diffVsActual = adjustedTotal !== null && validActual !== null ? validActual - adjustedTotal : null;

  return (
    <>
      <PageBreadcrumb section="BILLING" />
      <h1>Current Bill &amp; Forecast</h1>
      <p className="sub">Based on the COWD tiered residential rate ({forecast.schedule}).</p>
      <div className="grid">
        <div className="card hero stat">
          <small>Current bill to date</small>
          <b>{peso(forecast.current_bill)}</b>
        </div>
        <div className="card stat">
          <small>Projected bill at month end</small>
          <b>{peso(forecast.predicted_bill)}</b>
          <small>
            Projected use: {fmt(forecast.predicted_consumption, 2)} / {fmt(forecast.minimum_charge_volume, 0)} cu.m
            {forecast.predicted_consumption <= forecast.minimum_charge_volume ? " - minimum charge applies" : ""}
          </small>
        </div>
        <div className="card stat"><small>Used so far</small><b>{fmt(forecast.consumed_to_date, 2)} cu.m</b></div>
        <div className="card stat"><small>Projected for the month</small><b>{fmt(forecast.predicted_consumption, 2)} cu.m</b></div>
        <div className="card stat"><small>Cost per cubic meter</small><b>{peso(forecast.cost_per_cubic_meter)}</b></div>
      </div>

      <div className="card">
        <h2>Monthly usage (cu.m)</h2>
        <BarChart items={forecast.monthly_usage.map((month) => ({ label: month.month.slice(5, 7), value: month.cubic_meters }))} />
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Current bill to date breakdown</h2>
        <table>
          <tbody>
            {forecast.current_bill_breakdown.map((item) => (
              <tr key={item.label}>
                <td>{item.label}</td>
                <td>{fmt(item.cubic_meters, 2)} cu.m</td>
                <td>{item.rate ? `${peso(item.rate)}/cu.m` : ""}</td>
                <td>{peso(item.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Projected bill breakdown</h2>
        <table>
          <tbody>
            {forecast.breakdown.map((item) => (
              <tr key={item.label}>
                <td>{item.label}</td>
                <td>{fmt(item.cubic_meters, 2)} cu.m</td>
                <td>{item.rate ? `${peso(item.rate)}/cu.m` : ""}</td>
                <td>{peso(item.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-title-row">
          <div>
            <h2>Manual COWD Bill Calculator</h2>
            <p className="sub" style={{ marginBottom: 0 }}>
              Enter your own usage to verify consistency against the device or simulate a COWD tariff increase.
            </p>
          </div>
          <button type="button" className="ghost" onClick={fillFromDevice}>Use device total</button>
        </div>

        <form onSubmit={calculate} style={{ marginTop: 12 }}>
          <div className="tabs" role="tablist">
            <button type="button" className={unit === "cum" ? "on" : ""} onClick={() => switchUnit("cum")}>cu.m</button>
            <button type="button" className={unit === "liters" ? "on" : ""} onClick={() => switchUnit("liters")}>Liters</button>
          </div>

          <div className="calc-grid">
            <label className="field-label">
              Water consumption ({unit === "cum" ? "cu.m" : "Liters"})
              <input
                type="number"
                step="any"
                min="0"
                placeholder={unit === "cum" ? "e.g. 15" : "e.g. 15000"}
                value={usageInput}
                onChange={(event) => { setUsageInput(event.target.value); setCalcError(""); }}
                required
              />
            </label>
            <label className="field-label">
              Actual COWD bill (₱, optional)
              <input
                type="number"
                step="any"
                min="0"
                placeholder="e.g. 371.15"
                value={actualBillInput}
                onChange={(event) => { setActualBillInput(event.target.value); setCalcError(""); }}
              />
            </label>
            <label className="field-label">
              COWD rate increase (%, optional)
              <input
                type="number"
                step="any"
                min="0"
                max="500"
                placeholder="0"
                value={rateIncreaseInput}
                onChange={(event) => { setRateIncreaseInput(event.target.value); setCalcError(""); }}
              />
            </label>
          </div>

          {calcError && <p className="err" role="alert" style={{ marginTop: 10 }}>{calcError}</p>}
          <div style={{ marginTop: 12 }}>
            <button type="submit" disabled={calcBusy || !usageInput.trim()}>
              {calcBusy ? "Calculating…" : "Calculate COWD bill"}
            </button>
          </div>
        </form>

        {calcResult && baseTotal !== null && adjustedTotal !== null && (
          <div className="calc-result">
            {calculatedAt && (
              <div style={{ marginBottom: 8 }}>
                <span className="badge online">Calculated at {calculatedAt}</span>
              </div>
            )}
            <div className="card-title-row">
              <div>
                <small className="muted">
                  {increasePct > 0
                    ? `Estimated bill (+${fmt(increasePct, 1)}% COWD adjustment)`
                    : `Calculated COWD bill (${fmt(calcResult.cubic_meters, 3)} cu.m)`}
                </small>
                <div style={{ fontSize: "1.6rem", fontWeight: 800, marginTop: 2 }}>{peso(adjustedTotal)}</div>
                {increasePct > 0 && <small className="muted">Current tariff ({calcResult.schedule}): {peso(baseTotal)}</small>}
              </div>
              {diffVsDevice !== null && (
                <span className={`badge ${Math.abs(diffVsDevice) < 1 ? "online" : "warning"}`}>
                  {Math.abs(diffVsDevice) < 1
                    ? "Matches device"
                    : `${diffVsDevice > 0 ? "+" : "-"}${peso(Math.abs(diffVsDevice))} vs device`}
                </span>
              )}
            </div>

            <div className="grid" style={{ marginTop: 12, marginBottom: 10 }}>
              <div className="card stat" style={{ minHeight: 84 }}>
                <small>Device recorded</small>
                <b>{peso(forecast.current_bill)}</b>
                <small>{fmt(forecast.consumed_to_date, 3)} cu.m</small>
              </div>
              <div className="card stat" style={{ minHeight: 84 }}>
                <small>Manual calculation</small>
                <b>{peso(adjustedTotal)}</b>
                <small>{fmt(calcResult.cubic_meters, 3)} cu.m</small>
              </div>
            </div>

            {validActual !== null && diffVsActual !== null && (
              <div className={`banner ${Math.abs(diffVsActual) < 1 ? "s0" : "s1"}`} style={{ marginBottom: 10 }}>
                <span>
                  Paper COWD bill ({peso(validActual)}):{" "}
                  {Math.abs(diffVsActual) < 1
                    ? "Consistent with calculated bill"
                    : `${diffVsActual > 0 ? "+" : "-"}${peso(Math.abs(diffVsActual))} difference`}
                </span>
              </div>
            )}

            <table>
              <tbody>
                {calcResult.breakdown.map((item) => (
                  <tr key={item.label}>
                    <td>{item.label}</td>
                    <td>{fmt(item.cubic_meters, 2)} cu.m</td>
                    <td>{item.rate ? `${peso(item.rate)}/cu.m` : ""}</td>
                    <td>{peso(item.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {isAdmin && <AdminRateEditor onSaved={reload} />}

      {forecast.pressure_signal?.possible_leak && (
        <div className="banner s1" style={{ marginTop: 16 }}>
          <span>Pressure is {forecast.pressure_signal.drop_percent}% below its recent baseline. Possible leak risk; the projected bill uses measured water volume.</span>
        </div>
      )}
      <p className="sub" style={{ marginTop: 14 }}>
        The month-end estimate projects recent water-volume usage through the rest of this month. Pressure drops flag possible leak risk but do not directly change the COWD tariff. The final COWD invoice may differ.
      </p>
    </>
  );
}

import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api.js";
import BarChart from "../components/BarChart.jsx";
import PageBreadcrumb from "../components/PageBreadcrumb.jsx";
import useHousehold from "../hooks/useHousehold.js";
import useLoad from "../hooks/useLoad.js";
import { fmt, monthYear, when } from "../utils/format.js";

const currentMonthKey = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
};

const monthKey = (timestamp) => {
  const date = new Date(timestamp);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
};

const dateLabel = (key) => new Date(`${key}T12:00:00`).toLocaleDateString("en", {
  month: "short", day: "numeric", year: "numeric",
});

const metricDetails = {
  consumption: {
    dailyTitle: "Cumulative water consumption (L)",
    dailyDescription: "Total water consumed from the start of the month through each date.",
    hourlyTitle: "Hourly water consumption (L)",
    hourlyDescription: "Water consumed during each hour.",
    digits: 0,
  },
  flow: {
    dailyTitle: "Average daily flow rate (L/min)",
    dailyDescription: "Average sensor flow rate for each day.",
    hourlyTitle: "Average hourly flow rate (L/min)",
    hourlyDescription: "Average sensor flow rate during each hour.",
    digits: 2,
  },
  pressure: {
    dailyTitle: "Average daily pipe pressure (PSI)",
    dailyDescription: "Average sensor pressure for each day.",
    hourlyTitle: "Average hourly pipe pressure (PSI)",
    hourlyDescription: "Average sensor pressure during each hour.",
    digits: 1,
  },
  billing: {
    dailyTitle: "Estimated bill to date (₱)",
    dailyDescription: "Estimated bill accumulated through each date using current rates.",
    hourlyTitle: "Estimated bill to date by hour (₱)",
    hourlyDescription: "Estimated bill accumulated through each hour using current rates.",
    digits: 2,
  },
};

const monthlyMetricDetails = {
  consumption: {
    title: "Monthly Water Consumption (L)",
    description: "Total water consumed during each month.",
    field: "total_consumption_liters",
    digits: 0,
  },
  billing: {
    title: "Actual Monthly Bill (₱)",
    description: "Actual monthly charge calculated from recorded consumption using active COWD rates.",
    field: "estimated_bill_php",
    digits: 2,
  },
  pressure: {
    title: "Average Monthly Pipe Pressure (PSI)",
    description: "Average of the valid pressure readings recorded each month.",
    field: "average_pressure_psi",
    digits: 1,
  },
  flow: {
    title: "Average Monthly Flow Rate (L/min)",
    description: "Average sensor flow rate recorded each month.",
    field: "average_flow_rate_lpm",
    digits: 2,
  },
};

export default function Usage() {
  const [searchParams] = useSearchParams();
  const initialMonth = searchParams.get("month");
  const initialMetric = searchParams.get("metric");
  const household = useHousehold();
  const [selectedMonth, setSelectedMonth] = useState(() => (
    /^\d{4}-(0[1-9]|1[0-2])$/.test(initialMonth || "") ? initialMonth : currentMonthKey()
  ));
  const [metric, setMetric] = useState(() => (
    Object.prototype.hasOwnProperty.call(metricDetails, initialMetric) ? initialMetric : "consumption"
  ));
  const [monthlyMetric, setMonthlyMetric] = useState(() => (
    Object.prototype.hasOwnProperty.call(monthlyMetricDetails, initialMetric)
      ? initialMetric
      : "consumption"
  ));
  const [selectedDay, setSelectedDay] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [dateRange, setDateRange] = useState({ start: "", end: "" });
  const [dateError, setDateError] = useState("");
  const [readingPage, setReadingPage] = useState(1);
  const READINGS_PAGE_SIZE = 25;

  useEffect(() => {
    setReadingPage(1);
  }, [household?.id, selectedDay, dateRange.start, dateRange.end]);

  const monthlyUsage = useLoad(() => {
    if (!household) return Promise.resolve([]);
    const params = new URLSearchParams({
      period: "monthly",
      limit: dateRange.start || dateRange.end ? "366" : "12",
    });
    if (dateRange.start) params.set("start_date", dateRange.start);
    if (dateRange.end) params.set("end_date", dateRange.end);
    return api(`/households/${household.id}/usage/?${params}`);
  }, [household?.id, dateRange.start, dateRange.end], 30000);

  const monthlyMetrics = useLoad(() => {
    if (!household) return Promise.resolve([]);
    const params = new URLSearchParams();
    if (dateRange.start) params.set("start_date", dateRange.start);
    if (dateRange.end) params.set("end_date", dateRange.end);
    return api(`/households/${household.id}/monthly-metrics/?${params}`);
  }, [household?.id, dateRange.start, dateRange.end], 30000);

  const dailyUsage = useLoad(() => {
    if (!household) return Promise.resolve([]);
    const params = new URLSearchParams({ month: selectedMonth, metric });
    return api(`/households/${household.id}/metric-usage/?${params}`);
  }, [household?.id, selectedMonth, metric], 15000);

  const hourlyUsage = useLoad(() => {
    if (!household || !selectedDay) return Promise.resolve([]);
    const params = new URLSearchParams({ month: selectedMonth, metric, date: selectedDay });
    return api(`/households/${household.id}/metric-usage/?${params}`);
  }, [household?.id, selectedMonth, selectedDay, metric], 15000);

  const logs = useLoad(() => {
    if (!household) return Promise.resolve(null);
    const params = new URLSearchParams({
      household: household.id,
      page_size: String(READINGS_PAGE_SIZE),
      page: String(readingPage),
    });
    const logStart = selectedDay || dateRange.start;
    const logEnd = selectedDay || dateRange.end;
    if (logStart) params.set("start", `${logStart}T00:00:00`);
    if (logEnd) params.set("end", `${logEnd}T23:59:59`);
    return api(`/readings/?${params}`);
  }, [household?.id, selectedDay, dateRange.start, dateRange.end, readingPage], readingPage === 1 ? 15000 : 0);

  const monthlyMetricDetailsForChart = monthlyMetricDetails[monthlyMetric];
  const monthlyMetricItems = (monthlyMetrics.data || []).map((reading) => ({
    key: reading.month.slice(0, 7),
    label: monthYear(reading.month),
    value: reading[monthlyMetricDetailsForChart.field],
    selected: reading.month.slice(0, 7) === selectedMonth,
  }));
  const dailyItems = (dailyUsage.data || []).map((reading) => ({
    key: reading.label,
    label: dateLabel(reading.label),
    value: reading.value,
    selected: reading.label === selectedDay,
  }));
  const monthComparisonMax = Math.max(
    ...(dailyItems.map((reading) => reading.value || 0)),
    ...(monthlyUsage.data || []).map((reading) => reading.total_consumption),
    1,
  );
  const hourlyItems = (hourlyUsage.data || []).map((reading) => ({
    label: reading.label,
    value: reading.value,
  }));
  const detail = metricDetails[metric];

  const applyDates = (event) => {
    event.preventDefault();
    if (startDate && endDate && startDate > endDate) {
      setDateError("Start date must be on or before the end date.");
      return;
    }
    setDateError("");
    setDateRange({ start: startDate, end: endDate });
  };

  const clearDates = () => {
    setStartDate("");
    setEndDate("");
    setDateError("");
    setDateRange({ start: "", end: "" });
  };

  const selectMonth = (month, nextMetric = metric) => {
    if (!month) return;
    setSelectedMonth(month);
    setMetric(nextMetric);
    setSelectedDay("");
  };

  return <><PageBreadcrumb section="USAGE" /><h1>Usage History</h1><p className="sub">Compare monthly consumption, estimated bills, pressure and flow, then inspect a selected month by day and hour.</p>
    <div className="card chart-section">
      <div className="card-title-row"><h2>{monthlyMetricDetailsForChart.title}</h2><div className="chart-filters">
        <label className="month-picker">Compare metric <select value={monthlyMetric} onChange={(event) => setMonthlyMetric(event.target.value)}>
          {Object.entries(monthlyMetricDetails).map(([key, details]) => <option key={key} value={key}>{details.title}</option>)}
        </select></label>
        <label className="month-picker">View month <input type="month" value={selectedMonth} onChange={(event) => selectMonth(event.target.value)} /></label>
      </div></div>
      <p className="sub">{monthlyMetricDetailsForChart.description} Select a bar to view that month. Use the date range to compare older months.</p>
      <form className="date-filter" onSubmit={applyDates}>
        <label>Compare from <input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} /></label>
        <label>To <input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label>
        <button type="submit">Compare dates</button>
        <button type="button" className="ghost" onClick={clearDates}>Clear range</button>
      </form>
      {dateError && <p className="err">{dateError}</p>}
      {monthlyMetrics.error ? <p className="err">{monthlyMetrics.error}</p> : monthlyMetrics.loading
        ? <p className="muted">Loading monthly metrics…</p>
        : <BarChart
          items={monthlyMetricItems}
          digits={monthlyMetricDetailsForChart.digits}
          emptyMessage="No monthly readings were recorded for this period."
          onItemClick={(item) => selectMonth(item.key, monthlyMetric)}
        />}
    </div>

    <div className="card chart-section">
      <h2>{detail.dailyTitle} — {monthYear(`${selectedMonth}-01`)}</h2>
      <p className="sub">{detail.dailyDescription} Select a day to view the hourly graph.</p>
      {dailyUsage.error ? <p className="err">{dailyUsage.error}</p> : dailyUsage.loading
        ? <p className="muted">Loading daily details…</p>
        : <BarChart
          items={dailyItems}
          digits={detail.digits}
          maxValue={metric === "consumption" ? monthComparisonMax : undefined}
          emptyMessage="No readings were recorded for this month."
          onItemClick={(item) => setSelectedDay(item.key)}
        />}
    </div>

    {selectedDay && <div className="card chart-section">
      <h2>{detail.hourlyTitle} — {dateLabel(selectedDay)}</h2>
      <p className="sub">{detail.hourlyDescription}</p>
      {hourlyUsage.error ? <p className="err">{hourlyUsage.error}</p> : hourlyUsage.loading
        ? <p className="muted">Loading hourly totals…</p>
        : <BarChart items={hourlyItems} digits={detail.digits} emptyMessage="No readings were recorded on this date." />}
    </div>}

    <div className="card chart-section">
      <div className="card-title-row">
        <h2>{selectedDay ? `Sensor readings — ${dateLabel(selectedDay)}` : dateRange.start || dateRange.end ? "Readings for selected date range" : "Sensor readings"}</h2>
        {logs.data?.count != null && <span className="muted">{fmt(logs.data.count, 0)} total readings</span>}
      </div>
      {logs.error && <p className="err">{logs.error}</p>}
      <table><thead><tr><th>Time</th><th>Flow (L/min)</th><th>Pressure (PSI)</th><th>Status</th></tr></thead>
        <tbody>{logs.data?.results?.length ? logs.data.results.map((reading) => <tr key={reading.id}><td>{when(reading.timestamp)}</td><td>{fmt(reading.flow_rate, 2)}</td><td>{fmt(reading.pressure_level)}</td><td className={reading.is_anomalous ? "flag" : ""}>{reading.is_anomalous ? "Abnormal" : "Normal"}</td></tr>)
          : <tr><td colSpan="4" className="muted">{logs.loading ? "Loading readings…" : "No readings to show."}</td></tr>}</tbody></table>
      {(logs.data?.count ?? 0) > READINGS_PAGE_SIZE && (
        <div className="pagination-bar">
          <span className="muted">Page {readingPage} of {Math.max(1, Math.ceil((logs.data?.count ?? 0) / READINGS_PAGE_SIZE))}</span>
          <div className="pagination-actions">
            <button type="button" className="ghost" disabled={!logs.data?.previous || logs.loading} onClick={() => setReadingPage((page) => Math.max(1, page - 1))}>Previous</button>
            <button type="button" className="ghost" disabled={!logs.data?.next || logs.loading} onClick={() => setReadingPage((page) => page + 1)}>Next</button>
          </div>
        </div>
      )}
    </div>
  </>;
}

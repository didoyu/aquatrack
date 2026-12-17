import { useEffect, useState } from "react";
import { api } from "../api.js";
import HouseholdDashboard from "../components/HouseholdDashboard.jsx";
import PageBreadcrumb from "../components/PageBreadcrumb.jsx";
import useLoad from "../hooks/useLoad.js";
import { fmt, when } from "../utils/format.js";

const USER_ID_KEY = "aq_admin_dashboard_user_id";
const HOUSEHOLD_ID_KEY = "aq_admin_dashboard_household_id";
const USER_PAGE_KEY = "aq_admin_dashboard_user_page";

const storedPositiveInteger = (key, fallback) => {
  const value = Number(localStorage.getItem(key));
  return Number.isInteger(value) && value > 0 ? value : fallback;
};

const userName = (user) => [user.first_name, user.last_name].filter(Boolean).join(" ") || `User ${user.id}`;

export default function AdminDashboard() {
  const [selectedUserId, setSelectedUserId] = useState(() => storedPositiveInteger(USER_ID_KEY, null));
  const [selectedHouseholdId, setSelectedHouseholdId] = useState(() => storedPositiveInteger(HOUSEHOLD_ID_KEY, null));
  const [userPage, setUserPage] = useState(() => storedPositiveInteger(USER_PAGE_KEY, 1));
  const [readingPage, setReadingPage] = useState(1);
  const users = useLoad(() => api(`/auth/users/?page_size=50&page=${userPage}`), [userPage]);
  const userList = users.data?.results ?? [];
  const selectedUser = userList.find((user) => user.id === selectedUserId) ?? userList[0] ?? null;
  const households = selectedUser?.households ?? [];
  const selectedHousehold = households.find((household) => household.id === selectedHouseholdId)
    ?? households[0]
    ?? null;
  const readingsUrl = selectedHousehold
    ? `/readings/?household=${selectedHousehold.id}&page_size=20&page=${readingPage}`
    : null;
  const readings = useLoad(
    () => readingsUrl ? api(readingsUrl) : Promise.resolve(null),
    [readingsUrl],
    selectedHousehold && readingPage === 1 ? 5000 : 0,
  );

  useEffect(() => {
    if (!selectedUser) return;
    localStorage.setItem(USER_ID_KEY, String(selectedUser.id));
    localStorage.setItem(USER_PAGE_KEY, String(userPage));
    if (selectedHousehold) {
      localStorage.setItem(HOUSEHOLD_ID_KEY, String(selectedHousehold.id));
    } else {
      localStorage.removeItem(HOUSEHOLD_ID_KEY);
    }
  }, [selectedUser?.id, selectedHousehold?.id, userPage]);

  const selectUser = (userId) => {
    setSelectedUserId(Number(userId));
    setSelectedHouseholdId(null);
    setReadingPage(1);
  };
  const changeUserPage = (page) => {
    setSelectedUserId(null);
    setSelectedHouseholdId(null);
    setReadingPage(1);
    localStorage.removeItem(USER_ID_KEY);
    localStorage.removeItem(HOUSEHOLD_ID_KEY);
    localStorage.setItem(USER_PAGE_KEY, String(page));
    setUserPage(page);
  };
  const selectHousehold = (householdId) => {
    setSelectedHouseholdId(Number(householdId));
    setReadingPage(1);
  };

  return <>
    <PageBreadcrumb section="ADMIN · DASHBOARD" />
    <h1>Dashboard</h1>
    <p className="sub">Choose a household user to view the same water dashboard they see. Sensor health diagnostics and system logs are under Devices &amp; logs.</p>
    <div className="card">
      <div className="card-title-row"><h2>Select household user</h2><span className="muted">{users.data?.count ?? 0} accounts</span></div>
      {users.loading && <p className="muted" style={{ marginTop: 12 }}>Loading users…</p>}
      {users.error && <p className="err" role="alert" style={{ marginTop: 12 }}>Could not load users: {users.error}</p>}
      {!users.loading && !users.error && !userList.length && <p className="muted" style={{ marginTop: 12 }}>No user accounts found.</p>}
      {!!userList.length && <label className="admin-user-picker" style={{ marginTop: 14 }}>
        Household user
        <span className="admin-user-select-wrap">
          <select className="admin-user-select" value={selectedUser?.id ?? ""} onChange={(event) => selectUser(event.target.value)}>
          {userList.map((user) => {
              return <option key={user.id} value={user.id}>{userName(user)}</option>;
          })}
          </select>
        </span>
        <small className="muted">Your selection is saved on this browser.</small>
      </label>}
      {users.data?.count > 50 && <div className="card-title-row" style={{ marginTop: 12 }}>
        <span className="muted">Page {userPage} of {Math.ceil(users.data.count / 50)}</span>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" className="ghost" disabled={!users.data.previous} onClick={() => changeUserPage(Math.max(1, userPage - 1))}>Previous users</button>
          <button type="button" className="ghost" disabled={!users.data.next} onClick={() => changeUserPage(userPage + 1)}>Next users</button>
        </div>
      </div>}
      {selectedUser && <div style={{ borderTop: "1px solid var(--line)", marginTop: 18, paddingTop: 16 }}>
        <div className="card-title-row">
          <div><h2 style={{ marginBottom: 4 }}>{userName(selectedUser)}</h2></div>
          <span className="muted">Joined {when(selectedUser.date_joined)}</span>
        </div>
        {households.length > 1 && <label className="month-picker" style={{ marginTop: 14 }}>
          Household
          <select value={selectedHousehold?.id ?? ""} onChange={(event) => selectHousehold(event.target.value)}>
            {households.map((household) => <option key={household.id} value={household.id}>{household.name}</option>)}
          </select>
        </label>}
        {selectedHousehold
          ? <p className="muted" style={{ marginTop: 12 }}>
            Household: {selectedHousehold.name} · {[selectedHousehold.zone, selectedHousehold.barangay, selectedHousehold.municipality, selectedHousehold.province].filter(Boolean).join(", ") || selectedHousehold.address || "Address not provided"}
          </p>
          : <p className="muted" style={{ marginTop: 12 }}>This user has no household linked yet.</p>}
      </div>}
    </div>

    {selectedHousehold && <>
      <div className="card-title-row" style={{ marginTop: 16 }}>
        <div><h2>Household dashboard · {selectedHousehold.name}</h2><p className="sub">This is the same overview the selected household user sees.</p></div>
        <span className="live-chip"><i /> Refreshes every 3 seconds</span>
      </div>
      <HouseholdDashboard key={selectedHousehold.id} household={selectedHousehold} adminView />
      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-title-row"><h2>Sensor readings · {selectedHousehold.name}</h2><span className="live-chip"><i /> Latest page refreshes every 5 seconds</span></div>
        {readings.loading && <p className="muted" style={{ marginTop: 12 }}>Loading sensor readings…</p>}
        {readings.error && <p className="err" role="alert" style={{ marginTop: 12 }}>Could not load sensor readings: {readings.error}</p>}
        {!readings.loading && !readings.error && !readings.data?.results?.length && <p className="muted" style={{ marginTop: 12 }}>No sensor readings have been recorded for this household.</p>}
        {!!readings.data?.results?.length && <>
          <table style={{ marginTop: 12 }}>
            <thead><tr><th>Received</th><th>Sensor</th><th>Flow</th><th>Pressure</th><th>Meter total</th><th>Interval</th><th>Reading</th></tr></thead>
            <tbody>{readings.data.results.map((reading) => <tr key={reading.id}>
              <td>{when(reading.timestamp)}</td>
              <td>#{reading.sensor}</td>
              <td>{fmt(reading.flow_rate, 2)} L/min</td>
              <td>{reading.pressure_level == null ? "—" : `${fmt(reading.pressure_level, 1)} PSI`}</td>
              <td>{fmt(reading.water_volume, 2)} L</td>
              <td>{reading.sampling_interval}s</td>
              <td><span className={`badge ${reading.is_anomalous ? "offline" : "online"}`}>{reading.is_anomalous ? "Abnormal" : "Normal"}</span></td>
            </tr>)}</tbody>
          </table>
          <div className="card-title-row" style={{ marginTop: 12 }}>
            <span className="muted">{readings.data.count} total readings · page {readingPage}</span>
            <div style={{ display: "flex", gap: 8 }}>
              <button type="button" className="ghost" disabled={!readings.data.previous} onClick={() => setReadingPage((page) => Math.max(1, page - 1))}>Previous</button>
              <button type="button" className="ghost" disabled={!readings.data.next} onClick={() => setReadingPage((page) => page + 1)}>Next</button>
            </div>
          </div>
        </>}
      </div>
    </>}
  </>;
}

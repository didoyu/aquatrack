import { auth } from "../api.js";
import HouseholdDashboard from "../components/HouseholdDashboard.jsx";
import useHousehold from "../hooks/useHousehold.js";
import AdminDashboard from "./AdminDashboard.jsx";

export default function Dashboard() {
  if (auth.user()?.is_superuser === true) return <AdminDashboard />;
  return <HouseholdUserDashboard />;
}

function HouseholdUserDashboard() {
  const household = useHousehold();
  if (!household) return <p className="muted">No household is available to display. Ask an administrator to create one.</p>;
  return <HouseholdDashboard household={household} />;
}
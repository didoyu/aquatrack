import { api, auth } from "../api.js";
import useLoad from "./useLoad.js";

const ADMIN_HOUSEHOLD_KEY = "aq_admin_dashboard_household_id";

export default function useHousehold() {
  const { data } = useLoad(() => api("/households/"));
  const list = data?.results || [];
  if (auth.user()?.is_superuser === true) {
    const selectedId = Number(localStorage.getItem(ADMIN_HOUSEHOLD_KEY));
    if (Number.isInteger(selectedId) && selectedId > 0) {
      const match = list.find((item) => item.id === selectedId);
      if (match) return match;
    }
  }
  return list[0];
}
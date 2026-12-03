export const fmt = (n, d = 1) => (n == null ? "-" : Number(n).toFixed(d));
export const peso = (n) => (n == null ? "-" : "₱" + Number(n).toLocaleString("en-PH", { minimumFractionDigits: 2 }));
export const when = (t) => (t ? new Date(t).toLocaleString() : "-");
export const monthYear = (t) => new Date(`${t.slice(0, 10)}T12:00:00`).toLocaleString("en", { month: "short", year: "2-digit" });
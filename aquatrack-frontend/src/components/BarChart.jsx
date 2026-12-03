import { fmt } from "../utils/format.js";

export default function BarChart({
  items,
  digits,
  maxValue,
  emptyMessage = "No data yet. Start the simulator or connect a device.",
  onItemClick,
}) {
  const max = Math.max(maxValue || 0, ...items.map((item) => item.value), 1);
  if (!items.length) return <p className="muted">{emptyMessage}</p>;

  const Bar = onItemClick ? "button" : "div";
  const axisDigits = digits ?? (max < 10 ? 1 : 0);
  const ticks = [1, 0.75, 0.5, 0.25, 0].map((fraction) => max * fraction);
  return <div className="chart-with-axis">
    <div className="chart-y-axis" aria-hidden="true">
      {ticks.map((tick) => <span key={tick}>{Number(tick).toLocaleString("en", { maximumFractionDigits: axisDigits })}</span>)}
    </div>
    <div className="bars">{items.map((item) => (
      <Bar
        className={`bar${item.selected ? " selected" : ""}`}
        key={item.label}
        onClick={onItemClick ? () => onItemClick(item) : undefined}
        type={onItemClick ? "button" : undefined}
        aria-pressed={onItemClick ? Boolean(item.selected) : undefined}
        aria-label={onItemClick ? `${item.label}: ${fmt(item.value, digits ?? (item.value < 10 ? 1 : 0))}. Select to view details.` : undefined}
      >
        <em>{fmt(item.value, digits ?? (item.value < 10 ? 1 : 0))}</em>
        <i style={{ height: `${((item.value || 0) / max) * 100}%` }} />
        <span>{item.label}</span>
      </Bar>
    ))}</div>
  </div>;
}
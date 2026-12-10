export const LEVELS = ["Low", "Moderate", "High", "Severe"];

export const LEVEL_COLORS = {
  Low: "#16a34a",
  Moderate: "#f59e0b",
  High: "#ea580c",
  Severe: "#b91c1c",
};

export const DAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

export function levelColor(level) {
  return LEVEL_COLORS[level] || "#64748b";
}

export function levelClass(level) {
  return LEVELS.includes(level) ? `level-${level.toLowerCase()}` : "level-unknown";
}

export function to24Hour(hour12, period) {
  if (!hour12 || !period) return null;
  const h = Number(hour12) % 12;
  return period === "PM" ? h + 12 : h;
}

export function formatPercent(value) {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)}%`;
}

export function formatMinutes(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  const m = Math.max(1, Math.round(seconds / 60));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

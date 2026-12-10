import { formatMinutes, levelClass } from "../utils/traffic";

/** Route comparison cards (up to three). */
export default function TrafficRecommendation({ data, selectedRouteId, onSelect }) {
  if (!data) return null;

  return (
    <div className="routes-panel">
      <div className="routes-head">
        <div>
          <span className="section-kicker">ROUTE OPTIONS</span>
          <h4>
            {data.origin.name} → {data.destination.name}
          </h4>
          <p>
            {data.travel.day}, {data.travel.label}
          </p>
        </div>
        <span className={`mode-badge ${data.data_mode === "live" ? "live" : "historical"}`}>
          {data.data_mode === "live"
            ? "● Live traffic"
            : data.data_mode === "historical_provider"
            ? "◷ Typical traffic"
            : "◷ No traffic data"}
        </span>
      </div>

      <p className="data-mode-note">{data.data_mode_label}</p>
      <p className="route-recommendation">{data.recommendation}</p>

      <div className="route-cards">
        {data.routes.map((r) => (
          <button
            type="button"
            key={r.id}
            className={`route-card ${r.id === selectedRouteId ? "selected" : ""}`}
            onClick={() => onSelect(r.id)}
            aria-pressed={r.id === selectedRouteId}
          >
            <div className="route-card-top">
              <strong>{r.label}</strong>
              {r.recommended && <span className="recommended-tag">Recommended</span>}
            </div>
            <div className="route-name">{r.name}</div>
            <div className="route-stats">
              <div>
                <span>Time</span>
                <b>{r.duration_label}</b>
              </div>
              <div>
                <span>Distance</span>
                <b>{r.distance_km} km</b>
              </div>
              <div>
                <span>Traffic</span>
                <b className={`pill ${levelClass(r.condition)}`}>{r.condition}</b>
              </div>
            </div>
            {r.traffic_delay_s !== null && r.traffic_kind !== "none" && (
              <div className="route-extra">
                Traffic delay: {formatMinutes(r.traffic_delay_s)}
                {r.incident_count > 0 && ` · ${r.incident_count} incident(s)`}
                {r.jam_count > 0 && ` · ${r.jam_count} jam(s)`}
              </div>
            )}
            <p className="route-reason">{r.reason}</p>
            <small className="route-source">{r.condition_source}</small>
          </button>
        ))}
      </div>

      {data.notes.length > 0 && (
        <ul className="route-notes">
          {data.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

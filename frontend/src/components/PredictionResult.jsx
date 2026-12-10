import { useState } from "react";
import { formatMinutes, formatPercent, levelClass, levelColor } from "../utils/traffic";

function DataModeBadge({ mode }) {
  return mode === "live" ? (
    <span className="mode-badge live">● Uses live traffic</span>
  ) : (
    <span className="mode-badge historical">◷ Historical / model forecast</span>
  );
}

function LiveNow({ live, status }) {
  if (!live) {
    return (
      <div className="observed-card muted">
        <strong>Current traffic</strong>
        <p>{status?.reason || "Live traffic is not available."}</p>
      </div>
    );
  }
  return (
    <div className="observed-card">
      <div className="observed-head">
        <strong>Right now (observed)</strong>
        {live.observed_level && (
          <span className={`pill ${levelClass(live.observed_level)}`}>
            {live.observed_level}
          </span>
        )}
      </div>
      {live.current_speed_kmh !== undefined ? (
        <p>
          Nearest monitored road moving at <b>{live.current_speed_kmh} km/h</b>{" "}
          (normally {live.free_flow_speed_kmh} km/h)
          {live.road_closure && <b>. Road closed</b>}
          {live.current_travel_time_s && live.free_flow_travel_time_s
            ? `. Segment delay ≈ ${formatMinutes(
                Math.max(0, live.current_travel_time_s - live.free_flow_travel_time_s)
              )}`
            : ""}
          .
        </p>
      ) : (
        <p>Speed data unavailable for this road ({live.flow_error}).</p>
      )}
      {live.incident_count !== undefined && (
        <p>
          {live.incident_count === 0
            ? "No incidents reported nearby."
            : `${live.incident_count} incident(s) reported nearby.`}
        </p>
      )}
      <small>
        Source: {live.source} · {live.retrieved_at_label}
      </small>
    </div>
  );
}

function HourlyOutlook({ outlook, selectedHour }) {
  return (
    <div className="outlook">
      <div className="outlook-head">
        <strong>Day outlook</strong>
        <small>Model forecast from historical patterns</small>
      </div>
      <div className="outlook-bars" role="list">
        {outlook.map((o) => (
          <div
            key={o.hour}
            role="listitem"
            className={`outlook-bar ${o.hour === selectedHour ? "selected" : ""}`}
            title={`${o.label}: ${o.category}`}
            style={{ background: levelColor(o.category) }}
          />
        ))}
      </div>
      <div className="outlook-axis">
        <span>12 AM</span>
        <span>6 AM</span>
        <span>12 PM</span>
        <span>6 PM</span>
        <span>11 PM</span>
      </div>
    </div>
  );
}

export default function PredictionResult({ result }) {
  const [showDetails, setShowDetails] = useState(false);
  if (!result) return null;

  const { prediction, travel, location } = result;
  const category = prediction.category;

  return (
    <div className="result-content">
      <div className="result-top">
        <span className="section-kicker">PREDICTED TRAFFIC</span>
        <DataModeBadge mode={result.data_mode} />
      </div>

      <div className={`congestion-status ${levelClass(category)}`}>
        <div className="status-icon">
          {category === "Low" ? "✓" : category === "Moderate" ? "!" : "⚠"}
        </div>
        <div>
          <span>
            {location.name} · {travel.day}, {travel.label}
          </span>
          <strong>{category} congestion</strong>
        </div>
      </div>

      <div className="confidence-box">
        <div className="confidence-header">
          <span>Model confidence</span>
          <strong>{formatPercent(prediction.confidence)}</strong>
        </div>
        <div className="confidence-track">
          <div
            className="confidence-fill"
            style={{ width: formatPercent(prediction.confidence) }}
          />
        </div>
      </div>

      <p className="data-mode-note">{result.data_mode_label}</p>

      <LiveNow live={result.live_traffic} status={result.live_traffic_status} />

      <div className="recommendation">
        <span>💡</span>
        <div>
          <strong>Travel advice</strong>
          <ul>
            {result.recommendations.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      </div>

      <HourlyOutlook outlook={result.hourly_outlook} selectedHour={travel.hour} />

      <button
        type="button"
        className="details-toggle"
        onClick={() => setShowDetails((s) => !s)}
        aria-expanded={showDetails}
      >
        {showDetails ? "Hide" : "Why this prediction?"}
      </button>

      {showDetails && (
        <div className="details">
          <ul className="explanation">
            {result.explanation.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <table className="feature-table">
            <caption>Inputs given to the model</caption>
            <tbody>
              {Object.entries(result.features).map(([name, f]) => (
                <tr key={name}>
                  <th>{name}</th>
                  <td>{String(f.value)}</td>
                  <td>{f.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <small>
            Model {prediction.model.version} ({prediction.model.type}), test accuracy{" "}
            {formatPercent(prediction.model.accuracy)}.
          </small>
        </div>
      )}
    </div>
  );
}

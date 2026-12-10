import { useEffect, useState } from "react";
import { findRoutes, getStatus, predictCongestion } from "../services/api";
import { DAYS, to24Hour } from "../utils/traffic";
import "../App.css";
import LagosTrafficMap from "./LagosTrafficMap";
import LocationSearch from "./LocationSearch";
import PredictionResult from "./PredictionResult";
import TrafficRecommendation from "./TrafficRecommendation";

const HOURS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"];

function toPayload(place) {
  return {
    name: place.name,
    lat: place.lat,
    lon: place.lon,
    description: place.description,
    source: place.source,
  };
}

function TrafficPrediction() {
  // All inputs start empty on purpose.
  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const [day, setDay] = useState("");
  const [hour12, setHour12] = useState("");
  const [period, setPeriod] = useState("");

  const [prediction, setPrediction] = useState(null);
  const [routes, setRoutes] = useState(null);
  const [selectedRouteId, setSelectedRouteId] = useState(null);
  const [loading, setLoading] = useState(""); // "", "predict", "route"
  const [error, setError] = useState("");
  const [routeError, setRouteError] = useState("");
  const [serverStatus, setServerStatus] = useState(null);

  useEffect(() => {
    getStatus().then(setServerStatus).catch(() => setServerStatus(false));
  }, []);

  const hour = to24Hour(hour12, period);

  const validate = (needDestination) => {
    if (!origin) return "Choose your starting location from the suggestions.";
    if (needDestination && !destination)
      return "Add a destination to find the best route.";
    if (!day) return "Select your travel day.";
    if (hour === null) return "Select your travel time (hour and AM/PM).";
    return "";
  };

  const runPrediction = async (e) => {
    e?.preventDefault();
    const problem = validate(false);
    setError(problem);
    if (problem) return;

    setLoading("predict");
    setRouteError("");
    try {
      const result = await predictCongestion({ location: toPayload(origin), day, hour });
      setPrediction(result);
      setRoutes(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading("");
    }
  };

  const runRoutes = async () => {
    const problem = validate(true);
    setError(problem);
    if (problem) return;

    setLoading("route");
    setRouteError("");
    const [pred, rts] = await Promise.allSettled([
      predictCongestion({ location: toPayload(origin), day, hour }),
      findRoutes({
        origin: toPayload(origin),
        destination: toPayload(destination),
        day,
        hour,
      }),
    ]);
    if (pred.status === "fulfilled") setPrediction(pred.value);
    else setError(pred.reason.message);
    if (rts.status === "fulfilled") {
      setRoutes(rts.value);
      setSelectedRouteId(rts.value.recommended_id);
    } else {
      setRoutes(null);
      setRouteError(rts.reason.message);
    }
    setLoading("");
  };

  const liveConfigured = serverStatus?.live_traffic_configured;

  return (
    <main className="app-shell">
      <nav className="navbar">
        <div className="brand">
          <div className="brand-icon">🚦</div>
          <div>
            <h1>Lagos Traffic Predictor</h1>
            <span>AI traffic intelligence for Lagos commuters</span>
          </div>
        </div>
        <div className="nav-status" title={serverStatus?.traffic_provider || ""}>
          <span
            className={`online-dot ${
              serverStatus === false ? "offline" : liveConfigured ? "" : "partial"
            }`}
          />
          {serverStatus === null
            ? "Connecting…"
            : serverStatus === false
            ? "Server unreachable"
            : liveConfigured
            ? `Live traffic: ${serverStatus.traffic_provider}`
            : "Forecast mode (no live traffic)"}
        </div>
      </nav>

      <section className="hero hero-compact">
        <div className="hero-content">
          <div className="hero-badge">
            <span>✦</span>
            AI-POWERED TRAFFIC INTELLIGENCE
          </div>
          <h2>Lagos Traffic Predictor</h2>
          <p>Predict traffic. Discover smarter routes. Travel better.</p>
        </div>
      </section>

      <section className="prediction-section">
        <form className="planner-card" onSubmit={runPrediction} noValidate>
          <div className="planner-grid">
            <LocationSearch
              label="Starting location"
              placeholder="e.g. a Lagos area, road or landmark"
              value={origin}
              onChange={setOrigin}
              allowCurrentLocation
            />
            <LocationSearch
              label="Destination"
              placeholder="Where are you going?"
              value={destination}
              onChange={setDestination}
              optional
            />

            <div className="field">
              <label htmlFor="travel-day">Travel day</label>
              <select
                id="travel-day"
                value={day}
                onChange={(e) => setDay(e.target.value)}
              >
                <option value="" disabled>
                  Select day
                </option>
                {DAYS.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="travel-hour">Travel time</label>
              <div className="time-picker">
                <select
                  id="travel-hour"
                  aria-label="Hour"
                  value={hour12}
                  onChange={(e) => setHour12(e.target.value)}
                >
                  <option value="" disabled>
                    Hour
                  </option>
                  {HOURS.map((h) => (
                    <option key={h} value={h}>
                      {h}:00
                    </option>
                  ))}
                </select>
                <div className="ampm" role="group" aria-label="AM or PM">
                  {["AM", "PM"].map((p) => (
                    <button
                      key={p}
                      type="button"
                      className={period === p ? "active" : ""}
                      aria-pressed={period === p}
                      onClick={() => setPeriod(p)}
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>

          <div className="planner-actions">
            <button type="submit" className="predict-button" disabled={!!loading}>
              {loading === "predict" ? (
                <>
                  <span className="spinner" /> Predicting…
                </>
              ) : (
                <>
                  Predict Traffic <span>→</span>
                </>
              )}
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={runRoutes}
              disabled={!!loading}
            >
              {loading === "route" ? (
                <>
                  <span className="spinner dark" /> Finding routes…
                </>
              ) : (
                "Find Best Route"
              )}
            </button>
          </div>

          {error && (
            <div className="error-message" role="alert">
              <span>!</span>
              {error}
            </div>
          )}
        </form>

        {(prediction || routes || routeError) && (
          <div className="results-grid">
            <div className="results-column">
              {prediction && (
                <div className="result-card">
                  <PredictionResult result={prediction} />
                </div>
              )}
              {routeError && (
                <div className="error-message" role="alert">
                  <span>!</span>
                  {routeError}
                </div>
              )}
              {routes && (
                <div className="result-card">
                  <TrafficRecommendation
                    data={routes}
                    selectedRouteId={selectedRouteId}
                    onSelect={setSelectedRouteId}
                  />
                </div>
              )}
            </div>

            <div className="map-section">
              <div className="map-header">
                <div>
                  <span className="map-eyebrow">LAGOS TRAFFIC MAP</span>
                  <h2>{routes ? "Route comparison" : "Location analysis"}</h2>
                  <p>
                    {routes
                      ? "Click a route to compare it. The selected route is coloured by traffic."
                      : "Shaded area shows the predicted congestion level."}
                  </p>
                </div>
              </div>
              <LagosTrafficMap
                prediction={prediction}
                routes={routes}
                selectedRouteId={selectedRouteId}
                onSelectRoute={setSelectedRouteId}
              />
            </div>
          </div>
        )}
      </section>

      <footer className="footer">
        <div>
          <strong>🚦 Lagos Traffic Predictor</strong>
          <span>
            Predictions are estimates. Live data appears only when a traffic provider
            responds, and always shows its source and time.
          </span>
        </div>
        <p>Map data © OpenStreetMap contributors</p>
      </footer>
    </main>
  );
}

export default TrafficPrediction;

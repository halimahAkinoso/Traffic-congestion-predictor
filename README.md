# Lagos Traffic Predictor

**Predict traffic. Discover smarter routes. Travel better.**

An AI traffic tool for Lagos commuters. Choose a location, a day and an hour to
get a congestion forecast (Low / Moderate / High / Severe). Add a destination to
compare up to three routes.

- **Frontend:** React + Vite, Leaflet / React-Leaflet (Netlify)
- **Backend:** FastAPI (Render)
- **ML:** scikit-learn RandomForest, pandas, NumPy
- **Traffic data:** TomTom Traffic, Routing and Search, with keyless
  OpenStreetMap fallbacks (Photon for search, OSRM for routing)

## How it works

| User gives | Backend works out |
|---|---|
| Location (search or GPS) | Coordinates (TomTom Search → Photon → built-in Lagos places list) |
| Day | `day_of_week`, `is_weekend` |
| Hour (AM/PM) | `hour`, `is_peak_hour` (7–10, 16–19), `time_of_day` (same rules as the training data) |
| *(nothing)* | `avg_speed_kmh`, `incidents`: **live** from TomTom if the chosen time is the current hour; otherwise historical medians for that day and hour (`backend/models/traffic_baselines.json`) |
| *(nothing)* | `density_veh_per_km`: always the historical median (no traffic provider publishes density) |

Each response lists every model input with its source. The UI also labels each
result:

- **Live:** a TomTom measurement, shown with its retrieval time.
- **Historical / model forecast:** based on past patterns, not on current traffic.

### Route recommendations
- **With TomTom:** up to 3 routes. Travel times include live traffic for "now",
  or TomTom's typical traffic for a future departure.
- **Without TomTom:** OSRM routes. Times are free-flow estimates, and the
  congestion level is the ML model's prediction along the route. This is labelled
  as having no traffic data.
- **Labels:**
  - *Fastest* is the route with the shortest estimated time.
  - *Less congested* is used only when a route really has less delay.
  - All other routes are *Alternative*.
- **Recommendation:** a slower, less congested route is recommended only when
  it is within 5% or 3 minutes of the fastest. Every route shows its trade-off.
- When only one route exists, only that route is shown.

## Model versions

| | v1 (original notebook) | v2 (default) |
|---|---|---|
| Features | 11, including `segment_id` | 10, no `segment_id` |
| Test accuracy / weighted F1 (same temporal split) | 0.435 / 0.393 | 0.682 / 0.682 |

**Why v2:** most of the 118,797 `segment_id` values in the training data occur
only once. For any new location, v1 returns near-uniform probabilities (about
0.25 each) and predicts "Severe" whatever the time or speed.

v2 keeps the same data, temporal split, thresholds and pipeline as v1. It is
reproduced by `ml/scripts/train.py`, using 100 trees with `min_samples_leaf=50`
to stay about 14 MB in memory on Render. v1 is kept unchanged: it still serves
the legacy `POST /predict` endpoint and can be selected with `MODEL_VERSION=v1`.

**Caveat:** the training data covers all of Nigeria (latitude 4–14°), with only
about 700 records in Lagos. Predictions reflect time-of-day patterns much more
than local road conditions. The live TomTom data is what captures real Lagos
traffic.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/status` | Model and provider status (no secrets) |
| GET | `/api/locations/search?q=` | Lagos autocomplete |
| GET | `/api/locations/reverse?lat=&lon=` | Name for "use my current location" |
| POST | `/api/predict` | `{location:{name,lat?,lon?}, day, hour}` |
| POST | `/api/routes` | `{origin, destination, day, hour}` |
| POST | `/predict` | Legacy full-feature endpoint (v1 model), unchanged |

## Run locally

```bash
# backend
cd backend
python -m venv venv && venv\Scripts\activate   # Windows
pip install -r requirements-dev.txt
copy .env.example .env    # then add TOMTOM_API_KEY (optional)
uvicorn app.main:app --reload
python -m pytest -q       # 30 offline tests (providers mocked)

# frontend
cd frontend
npm install
npm run dev               # uses VITE_API_URL, default http://127.0.0.1:8000
```

## Deploy

**Render (backend).** Root directory: `backend`.
- Build: `pip install -r requirements.txt`
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Environment variables: `TOMTOM_API_KEY`, plus optionally `CORS_ORIGINS`
  (see `backend/.env.example`).

Without a key the app still works in forecast mode, using OpenStreetMap search
and routes.

**Netlify (frontend).**
- Build: `npm run build`
- Publish: `dist`
- Environment variable: `VITE_API_URL=https://<your-render-service>.onrender.com`

### TomTom key
1. Create a free account at developer.tomtom.com. The Freemium plan includes
   2,500 non-tile requests per day and needs no card.
2. Copy the default API key into `TOMTOM_API_KEY` on Render.

API cost per user action:
- One prediction: 2 calls (flow and incidents).
- One route search: 1 call.
- Each autocomplete search that isn't already cached: 1 call.

Responses are cached for 2 minutes (traffic) and 24 hours (geocoding).

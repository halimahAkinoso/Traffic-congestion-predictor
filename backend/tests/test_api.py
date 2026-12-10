"""Backend tests. Network calls are mocked so the suite runs offline.

Run from backend/:  python -m pytest -q
"""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services import features as F
from app.services import geocoding, http, prediction_service, route_service
from app.services.providers import base, osm, tomtom
from app.services.http import ProviderError

# ----------------------------------------------------------- fixtures / data
FLOW = {"flowSegmentData": {
    "frc": "FRC2", "currentSpeed": 14, "freeFlowSpeed": 48,
    "currentTravelTime": 300, "freeFlowTravelTime": 90, "confidence": 0.95,
    "roadClosure": False,
    "coordinates": {"coordinate": [{"latitude": 6.50, "longitude": 3.37},
                                   {"latitude": 6.51, "longitude": 3.371}]},
}}
INCIDENTS = {"incidents": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [3.372, 6.505]},
     "properties": {"iconCategory": 1, "magnitudeOfDelay": 3,
                    "events": [{"description": "Accident"}], "from": "Herbert Macaulay Way",
                    "to": "Jibowu", "delay": 420, "roadNumbers": []}},
    {"type": "Feature", "geometry": {"type": "LineString",
                                     "coordinates": [[3.37, 6.50], [3.371, 6.51], [3.372, 6.52]]},
     "properties": {"iconCategory": 6, "magnitudeOfDelay": 2,
                    "events": [{"description": "Stationary traffic"}], "delay": 200}},
]}


def tt_route(travel, no_traffic, delay, length, streets, sections=()):
    pts = [{"latitude": 6.60 - i * 0.01, "longitude": 3.35 + i * 0.005} for i in range(20)]
    offs = [i * length // len(streets) for i in range(len(streets))]
    return {
        "summary": {"lengthInMeters": length, "travelTimeInSeconds": travel,
                    "trafficDelayInSeconds": delay, "noTrafficTravelTimeInSeconds": no_traffic},
        "legs": [{"points": pts}],
        "sections": [{"sectionType": "TRAFFIC", "startPointIndex": a, "endPointIndex": b,
                      "simpleCategory": c, "delayInSeconds": 120, "effectiveSpeedInKmh": 9}
                     for a, b, c in sections],
        "guidance": {"instructions": [{"street": s, "routeOffsetInMeters": o}
                                      for s, o in zip(streets, offs)]},
    }


ROUTES = {"routes": [
    tt_route(2400, 1500, 900, 26000, ["Ikorodu Road", "Third Mainland Bridge"], [(2, 8, "JAM")]),
    tt_route(2520, 2300, 220, 29000, ["Agege Motor Road", "Western Avenue"]),
    tt_route(3300, 2100, 1200, 31000, ["Apapa Road", "Eko Bridge"], [(1, 4, "ROAD_WORK")]),
]}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    http.cache._data.clear()
    yield
    http.cache._data.clear()


@pytest.fixture
def live(monkeypatch):
    """Pretend a TomTom key is configured and mock TomTom HTTP responses."""
    monkeypatch.setattr(config.settings.__class__, "tomtom_enabled", property(lambda s: True))

    async def fake_get_json(provider, url, params=None):
        assert params["key"] == "test-key"
        if "flowSegmentData" in url:
            return FLOW
        if "incidentDetails" in url:
            return INCIDENTS
        if "calculateRoute" in url:
            return ROUTES
        if "/search/" in url:
            return {"results": [{"type": "Street", "position": {"lat": 6.6, "lon": 3.35},
                                 "address": {"streetName": "Allen Avenue",
                                             "freeformAddress": "Allen Avenue, Ikeja"}}]}
        raise AssertionError(url)

    monkeypatch.setattr(tomtom, "_key", lambda: {"key": "test-key"})
    monkeypatch.setattr(tomtom, "get_json", fake_get_json)


@pytest.fixture
def no_network(monkeypatch):
    async def fail(*a, **k):
        raise ProviderError("OSM", "the service timed out")
    monkeypatch.setattr(osm, "get_json", fail)


client = TestClient(app)
YABA = {"name": "Yaba", "lat": 6.5095, "lon": 3.3711}


# ------------------------------------------------------- feature engineering
@pytest.mark.parametrize("hour,tod,peak", [
    (0, "Night", 0), (4, "Night", 0), (5, "Morning", 0), (7, "Morning", 1),
    (11, "Morning", 0), (12, "Afternoon", 0), (16, "Afternoon", 1),
    (17, "Evening", 1), (20, "Evening", 0), (21, "Night", 0), (23, "Night", 0),
])
def test_time_features_match_training_rules(hour, tod, peak):
    row, prov = F.build_features(6.5, 3.4, "Saturday", hour)
    assert row["time_of_day"] == tod
    assert row["is_peak_hour"] == peak
    assert row["is_weekend"] == 1
    assert "Historical" in prov["avg_speed_kmh"]
    assert set(row) == {"lat", "lon", "hour", "avg_speed_kmh", "density_veh_per_km",
                        "incidents", "day_of_week", "is_weekend", "is_peak_hour", "time_of_day"}


def test_live_inputs_override_speed_and_incidents_only():
    row, prov = F.build_features(6.5, 3.4, "Monday", 8,
                                 F.LiveInputs(speed_kmh=12.3, incidents=9, source="TomTom",
                                              retrieved_at="8:01 AM WAT"))
    assert row["avg_speed_kmh"] == 12.3
    assert row["incidents"] == F.MAX_TRAINING_INCIDENTS  # clipped to training range
    assert prov["avg_speed_kmh"].startswith("Live")
    assert "no provider publishes density" in prov["density_veh_per_km"]


def test_next_departure():
    monday_9 = datetime(2026, 12, 14, 9, 30, tzinfo=F.LAGOS_OFFSET)
    assert F.next_departure("Monday", 9, monday_9) is None
    assert F.next_departure("Monday", 8, monday_9).day == 21  # passed -> next week
    assert F.next_departure("Tuesday", 7, monday_9).day == 15
    assert F.hour_label(0) == "12:00 AM" and F.hour_label(13) == "1:00 PM"


# --------------------------------------------------------------- geocoding
def test_local_search_and_aliases():
    assert geocoding.local_matches("festac")[0].name == "Festac Town"
    assert geocoding.local_matches("vi")[0].name == "Victoria Island"
    names = [p.name for p in geocoding.local_matches("lek")]
    assert "Lekki" in names and "Lekki Phase 1" in names


def test_search_falls_back_to_local_when_geocoders_fail(no_network):
    r = client.get("/api/locations/search", params={"q": "Surulere"}).json()
    assert r["results"][0]["name"] == "Surulere"
    assert "timed out" in r["geocoder_note"]


def test_unknown_location_returns_clear_404(no_network):
    r = client.post("/api/predict", json={"location": {"name": "qqzzxx"}, "day": "Monday", "hour": 8})
    assert r.status_code == 404
    assert "couldn't find" in r.json()["detail"]


def test_location_outside_lagos_rejected():
    r = client.post("/api/predict", json={"location": {"name": "Abuja", "lat": 9.07, "lon": 7.4},
                                          "day": "Monday", "hour": 8})
    assert r.status_code == 422


def test_validation_errors():
    assert client.post("/api/predict", json={"location": YABA, "day": "Funday", "hour": 8}).status_code == 422
    assert client.post("/api/predict", json={"location": YABA, "day": "Monday", "hour": 24}).status_code == 422


# -------------------------------------------------------------- prediction
def test_prediction_without_provider_is_labelled_historical():
    r = client.post("/api/predict", json={"location": YABA, "day": "Monday", "hour": 8}).json()
    assert r["data_mode"] == "historical"
    assert r["live_traffic"] is None
    assert r["live_traffic_status"]["available"] is False
    assert r["prediction"]["category"] in prediction_service.LEVELS
    assert 0 < r["prediction"]["confidence"] <= 1
    assert len(r["hourly_outlook"]) == 24
    assert r["explanation"] and r["recommendations"]


def test_tomtom_parsing(live):
    import asyncio
    flow, inc = asyncio.run(tomtom.live_conditions(6.5, 3.37))
    assert flow.current_speed_kmh == 14 and round(flow.speed_ratio, 2) == 0.29
    assert prediction_service.observed_level(flow) == "Severe"
    assert [i.category for i in inc] == ["Accident", "Jam"]
    assert [i.counts_as_incident for i in inc] == [True, False]
    assert inc[1].lat == 6.51  # middle vertex of the LineString


def test_live_prediction_for_current_hour(live, monkeypatch):
    monkeypatch.setattr(F, "is_current_slot", lambda d, h, now=None: True)
    monkeypatch.setattr(prediction_service.F, "is_current_slot", lambda d, h, now=None: True)
    r = client.post("/api/predict", json={"location": YABA, "day": "Monday", "hour": 8}).json()
    assert r["data_mode"] == "live"
    assert r["features"]["avg_speed_kmh"]["value"] == 14
    assert r["features"]["incidents"]["value"] == 1  # the jam is not an incident
    assert r["live_traffic"]["observed_level"] == "Severe"
    assert r["live_traffic"]["source"] == "TomTom"


def test_future_hour_shows_live_now_but_predicts_historically(live, monkeypatch):
    monkeypatch.setattr(prediction_service.F, "is_current_slot", lambda d, h, now=None: False)
    r = client.post("/api/predict", json={"location": YABA, "day": "Sunday", "hour": 3}).json()
    assert r["data_mode"] == "historical"
    assert r["live_traffic"]["observed"] is True
    assert "Historical" in r["features"]["avg_speed_kmh"]["source"]


def test_provider_failure_falls_back_to_historical(monkeypatch):
    monkeypatch.setattr(config.settings.__class__, "tomtom_enabled", property(lambda s: True))
    monkeypatch.setattr(tomtom, "_key", lambda: {"key": "k"})

    async def boom(*a, **k):
        raise ProviderError("TomTom", "rate limit reached, try again shortly", 429)
    monkeypatch.setattr(tomtom, "get_json", boom)
    monkeypatch.setattr(prediction_service.F, "is_current_slot", lambda d, h, now=None: True)
    r = client.post("/api/predict", json={"location": YABA, "day": "Monday", "hour": 8}).json()
    assert r["data_mode"] == "historical"
    assert "rate limit" in r["live_traffic_status"]["reason"]


# ------------------------------------------------------------------ routes
def test_tomtom_routes_are_labelled_and_compared(live):
    r = client.post("/api/routes", json={"origin": YABA,
                                         "destination": {"name": "Ikoyi", "lat": 6.4549, "lon": 3.4365},
                                         "day": "Monday", "hour": 8}).json()
    labels = [x["label"] for x in r["routes"]]
    assert labels == ["Fastest Route", "Alternative Route", "Less Congested Route"] or \
        labels == ["Fastest Route", "Less Congested Route", "Alternative Route"]
    fastest = r["routes"][0]
    assert fastest["duration_s"] == 2400
    assert fastest["roads"] == ["Ikorodu Road", "Third Mainland Bridge"]
    assert fastest["jam_count"] == 1 and fastest["sections"][0]["category"] == "Jam"
    less = next(x for x in r["routes"] if x["label"] == "Less Congested Route")
    assert less["duration_s"] == 2520  # 2 min slower, far less delay
    # within the near-tie window (5%), so the less congested route is recommended
    assert r["recommended_id"] == less["id"]
    assert "traffic delay" in less["reason"]
    assert r["data_mode"] in ("live", "historical_provider")


def test_slow_less_congested_route_is_not_recommended():
    mk = lambda i, dur, delay: {"id": f"r{i}", "duration_s": dur, "distance_m": 10000,
                                "traffic_delay_s": delay, "traffic_kind": "live",
                                "predicted_level": {"category": "High"}}
    routes = route_service._label_routes([mk(1, 1800, 900), mk(2, 2700, 60)])
    best, why = route_service._recommend(routes)
    assert routes[1]["label"] == "Less Congested Route"
    assert best["id"] == "r1" and "longer overall" in why


def test_single_route_has_no_invented_alternatives(monkeypatch):
    async def one(o, d):
        return [base.RouteOption(provider="OpenStreetMap (OSRM)", distance_m=5000,
                                 duration_s=600, points=[[6.5, 3.37], [6.48, 3.38]],
                                 roads=["Herbert Macaulay Way"])]
    monkeypatch.setattr(osm, "osrm_routes", one)
    r = client.post("/api/routes", json={"origin": YABA,
                                         "destination": {"name": "Ebute Metta", "lat": 6.485, "lon": 3.38},
                                         "day": "Monday", "hour": 8}).json()
    assert len(r["routes"]) == 1 and r["routes"][0]["recommended"]
    assert r["data_mode"] == "none"
    assert "No traffic data" in r["data_mode_label"]
    assert r["routes"][0]["condition_source"].startswith("ML model")


def test_routing_unavailable_returns_503(no_network):
    r = client.post("/api/routes", json={"origin": YABA,
                                         "destination": {"name": "Ikoyi", "lat": 6.4549, "lon": 3.4365},
                                         "day": "Monday", "hour": 8})
    assert r.status_code == 503


def test_same_origin_and_destination_rejected():
    r = client.post("/api/routes", json={"origin": YABA, "destination": YABA,
                                         "day": "Monday", "hour": 8})
    assert r.status_code == 422


# ------------------------------------------------------------------ legacy
def test_legacy_predict_endpoint_unchanged():
    r = client.post("/predict", json=dict(
        segment_id="LAG-001", lat=6.52, lon=3.38, hour=8, avg_speed_kmh=25,
        density_veh_per_km=70, incidents=2, day_of_week="Monday", is_weekend=0,
        is_peak_hour=1, time_of_day="Morning"))
    assert r.status_code == 200
    assert set(r.json()) == {"congestion_category", "confidence"}


def test_status_never_leaks_key(live):
    body = client.get("/api/status").text
    assert "test-key" not in body

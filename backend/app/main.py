from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.config import in_lagos, settings
from app.model_service import active_version, load_model, model_info, predict_congestion
from app.schemas import (
    LocationInput,
    RouteRequest,
    SimplePredictionRequest,
    TrafficPredictionRequest,
    TrafficPredictionResponse,
)
from app.services import geocoding, prediction_service, route_service
from app.services.http import close_client
from app.services.providers import status as provider_status
from app.services.providers.base import Place

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    load_model(active_version())  # fail fast if the model file is missing
    yield
    await close_client()


app = FastAPI(
    title="Lagos Traffic Congestion Predictor",
    description="AI-powered traffic congestion prediction and route recommendation API",
    version="2.0.0",
    lifespan=lifespan,
)


# CORS configuration (override with the CORS_ORIGINS env var, comma separated)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    return {
        "message": "Lagos Traffic Congestion Predictor API",
        "status": "running"
    }


@app.get("/health")
def health():
    return {
        "status": "healthy"
    }


@app.get("/api/status")
def api_status():
    """What the server can do right now (never includes secrets)."""
    return {"model": model_info(), **provider_status()}


# ------------------------------------------------------------ locations
@app.get("/api/locations/search")
async def search_locations(q: str = Query(..., min_length=1, max_length=120),
                           limit: int = Query(6, ge=1, le=10)):
    return await geocoding.search(q, limit)


@app.get("/api/locations/reverse")
async def reverse_location(lat: float = Query(..., ge=-90, le=90),
                           lon: float = Query(..., ge=-180, le=180)):
    try:
        return (await geocoding.reverse(lat, lon)).to_dict()
    except ValueError:
        raise HTTPException(422, "Your current location appears to be outside Lagos. "
                                 "Please search for a Lagos location instead.")


async def _resolve(loc: LocationInput, role: str) -> Place:
    if loc.lat is not None:
        if not in_lagos(loc.lat, loc.lon):
            raise HTTPException(422, f"The {role} “{loc.name}” is outside Lagos.")
        return Place(name=loc.name, lat=loc.lat, lon=loc.lon,
                     description=loc.description or "", source=loc.source or "")
    place = await geocoding.resolve(loc.name)
    if place is None:
        raise HTTPException(404, f"We couldn't find “{loc.name}” in Lagos. "
                                 "Try a nearby area, road or landmark and pick a suggestion.")
    return place


# ----------------------------------------------------------- prediction
@app.post("/api/predict")
async def predict_simple(request: SimplePredictionRequest):
    place = await _resolve(request.location, "location")
    return await prediction_service.predict(place, request.day, request.hour)


# --------------------------------------------------------------- routes
@app.post("/api/routes")
async def recommend_routes(request: RouteRequest):
    origin = await _resolve(request.origin, "starting point")
    dest = await _resolve(request.destination, "destination")
    try:
        return await route_service.recommend(origin, dest, request.day, request.hour)
    except route_service.RoutingUnavailable as e:
        raise HTTPException(503 if "unavailable" in str(e).lower() else 422, str(e))


# ------------------------------------------------- legacy v1 (unchanged)
@app.post(
    "/predict",
    response_model=TrafficPredictionResponse
)
def predict(
    request: TrafficPredictionRequest
):
    return predict_congestion(
        request.model_dump()
    )

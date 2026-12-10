import { useEffect, useMemo } from "react";
import {
  Circle,
  CircleMarker,
  MapContainer,
  Marker,
  Polyline,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
} from "react-leaflet";
import L from "leaflet";

import "leaflet/dist/leaflet.css";
import { LEVELS, levelColor, formatMinutes } from "../utils/traffic";

const LAGOS_CENTER = [6.5244, 3.3792];

function pin(letter, color) {
  return L.divIcon({
    className: "map-pin",
    html: `<span style="background:${color}"><b>${letter}</b></span>`,
    iconSize: [30, 30],
    iconAnchor: [15, 30],
    popupAnchor: [0, -28],
  });
}

const START_ICON = pin("A", "#2563eb");
const END_ICON = pin("B", "#0f172a");

function FitView({ bounds, center }) {
  const map = useMap();
  useEffect(() => {
    if (bounds && bounds.length > 1) {
      map.fitBounds(bounds, { padding: [40, 40], maxZoom: 15 });
    } else if (center) {
      map.setView(center, 14);
    }
  }, [map, bounds, center]);
  return null;
}

export default function LagosTrafficMap({
  prediction,
  routes,
  selectedRouteId,
  onSelectRoute,
}) {
  const location = prediction?.location;
  const center = useMemo(
    () => (location ? [location.lat, location.lon] : null),
    [location]
  );

  const bounds = useMemo(() => {
    if (!routes?.routes?.length) return null;
    return routes.routes.flatMap((r) => r.points);
  }, [routes]);

  const live = prediction?.live_traffic;
  const category = prediction?.prediction?.category;
  const ordered = routes?.routes
    ? [...routes.routes].sort(
        (a, b) => (a.id === selectedRouteId) - (b.id === selectedRouteId)
      )
    : [];

  return (
    <div className="traffic-map">
      <MapContainer
        center={center || LAGOS_CENTER}
        zoom={12}
        scrollWheelZoom
        style={{ height: "100%", width: "100%" }}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <FitView bounds={bounds} center={center} />

        {/* Predicted congestion around the selected location */}
        {location && category && (
          <Circle
            center={[location.lat, location.lon]}
            radius={900}
            pathOptions={{
              color: levelColor(category),
              fillColor: levelColor(category),
              fillOpacity: 0.22,
              weight: 2,
            }}
          >
            <Popup>
              <strong>{location.name}</strong>
              <br />
              Predicted: <b>{category}</b> ({prediction.travel.day}{" "}
              {prediction.travel.label})
              <br />
              <small>
                {prediction.data_mode === "live"
                  ? "Uses live traffic"
                  : "Historical/model-based forecast"}
              </small>
            </Popup>
          </Circle>
        )}

        {/* Live observed speed on the nearest monitored road */}
        {live?.segment?.length > 1 && (
          <Polyline
            positions={live.segment}
            pathOptions={{
              color: levelColor(live.observed_level),
              weight: 7,
              opacity: 0.9,
            }}
          >
            <Popup>
              <strong>Observed now</strong> ({live.flow_source})
              <br />
              {live.current_speed_kmh} km/h (free flow {live.free_flow_speed_kmh} km/h)
              <br />
              Congestion: <b>{live.observed_level}</b>
              <br />
              <small>Retrieved {live.retrieved_at_label}</small>
            </Popup>
          </Polyline>
        )}

        {live?.incidents?.map((inc, i) => (
          <CircleMarker
            key={`inc-${i}`}
            center={[inc.lat, inc.lon]}
            radius={7}
            pathOptions={{
              color: "#ffffff",
              weight: 2,
              fillColor: inc.counts_as_incident ? "#7c3aed" : "#ea580c",
              fillOpacity: 1,
            }}
          >
            <Popup>
              <strong>{inc.category}</strong>
              <br />
              {inc.description}
              {inc.road && (
                <>
                  <br />
                  {inc.road}
                </>
              )}
              {inc.delay_s ? (
                <>
                  <br />
                  Delay: {formatMinutes(inc.delay_s)}
                </>
              ) : null}
              <br />
              <small>Reported by {live.incident_source}</small>
            </Popup>
          </CircleMarker>
        ))}

        {/* Routes: unselected first, selected on top */}
        {ordered.map((r) => {
          const selected = r.id === selectedRouteId;
          return (
            <Polyline
              key={r.id}
              positions={r.points}
              eventHandlers={{ click: () => onSelectRoute?.(r.id) }}
              pathOptions={{
                color: selected ? levelColor(r.condition) : "#64748b",
                weight: selected ? 8 : 5,
                opacity: selected ? 0.95 : 0.55,
                dashArray: r.recommended || selected ? null : "6 8",
              }}
            >
              <Tooltip sticky>
                {r.label}
                {r.recommended ? " (recommended)" : ""}: {r.duration_label},{" "}
                {r.distance_km} km, {r.condition}
              </Tooltip>
            </Polyline>
          );
        })}

        {/* Traffic jams / incidents reported along the selected route */}
        {routes?.routes
          ?.filter((r) => r.id === selectedRouteId)
          .flatMap((r) =>
            r.sections.map((s, i) => (
              <Polyline
                key={`${r.id}-sec-${i}`}
                positions={s.points}
                pathOptions={{
                  color: s.category === "Jam" ? "#b91c1c" : "#7c3aed",
                  weight: 10,
                  opacity: 0.85,
                }}
              >
                <Tooltip sticky>
                  {s.category}
                  {s.delay_s ? `, +${formatMinutes(s.delay_s)}` : ""}
                  {s.speed_kmh ? `, ${s.speed_kmh} km/h` : ""}
                </Tooltip>
              </Polyline>
            ))
          )}

        {routes && (
          <>
            <Marker
              position={[routes.origin.lat, routes.origin.lon]}
              icon={START_ICON}
            >
              <Popup>Start: {routes.origin.name}</Popup>
            </Marker>
            <Marker
              position={[routes.destination.lat, routes.destination.lon]}
              icon={END_ICON}
            >
              <Popup>Destination: {routes.destination.name}</Popup>
            </Marker>
          </>
        )}
      </MapContainer>

      <div className="map-legend">
        {LEVELS.map((l) => (
          <span key={l}>
            <i style={{ background: levelColor(l) }} />
            {l}
          </span>
        ))}
        {live?.incidents?.length > 0 && (
          <span>
            <i style={{ background: "#7c3aed" }} />
            Incident
          </span>
        )}
      </div>
    </div>
  );
}

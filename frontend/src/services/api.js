const API_URL =
  import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
  } catch (err) {
    if (err.name === "AbortError") throw err; // a superseded autocomplete request
    throw new Error(
      "Can't reach the prediction server. Check your connection and try again.",
      { cause: err }
    );
  }

  let body;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (!response.ok) {
    const detail = body?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
        ? "Please check the form: some values are missing or invalid."
        : `The server returned an error (${response.status}).`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return body;
}

export function getStatus() {
  return request("/api/status");
}

export function searchLocations(query, { signal } = {}) {
  const params = new URLSearchParams({ q: query, limit: "6" });
  return request(`/api/locations/search?${params}`, { signal });
}

export function reverseLocation(lat, lon) {
  const params = new URLSearchParams({ lat: String(lat), lon: String(lon) });
  return request(`/api/locations/reverse?${params}`);
}

export function predictCongestion({ location, day, hour }) {
  return request("/api/predict", {
    method: "POST",
    body: JSON.stringify({ location, day, hour }),
  });
}

export function findRoutes({ origin, destination, day, hour }) {
  return request("/api/routes", {
    method: "POST",
    body: JSON.stringify({ origin, destination, day, hour }),
  });
}

// Legacy endpoint (full manual feature input), kept for compatibility.
export function predictTraffic(data) {
  return request("/predict", { method: "POST", body: JSON.stringify(data) });
}

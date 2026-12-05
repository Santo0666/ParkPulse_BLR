/**
 * ParkPulse BLR — REST API Client Wrappers
 * Pure Fetch wrappers with clean error handling and zero side effects.
 */

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      Accept: "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const payload = await response.json();
      if (payload && typeof payload.detail === "string") {
        detail = payload.detail;
      }
    } catch {
      // Preserve status code detail if body is not JSON.
    }
    throw new Error(detail);
  }

  return response.json();
}

/**
 * Fetch all Bengaluru parking zones with coordinates and BTP rule configurations.
 */
export function fetchZones() {
  return requestJson("/api/zones");
}

/**
 * Fetch live slot states, optionally filtered by zone_id.
 */
export function fetchSlots(zoneId = null) {
  const params = new URLSearchParams();
  if (zoneId) {
    params.set("zone_id", zoneId);
  }
  const qs = params.toString();
  return requestJson(qs ? `/api/slots?${qs}` : "/api/slots");
}

/**
 * Progressive 50m -> 100m -> +50m vehicle-fit and BTP-legal slot search.
 */
export function searchSlots({
  lat,
  lng,
  vehicleType = "compact_car",
  simDate = null,
  simTime = null,
}) {
  const params = new URLSearchParams({
    lat: String(lat),
    lng: String(lng),
    vehicle_type: vehicleType,
  });
  if (simDate) {
    params.set("sim_date", simDate);
  }
  if (simTime) {
    params.set("sim_time", simTime);
  }
  return requestJson(`/api/slots/search?${params.toString()}`);
}

/**
 * Fetch live occupancy and sustainability metrics (cruising mins & CO2 saved).
 */
export function fetchMetrics(zoneId = null) {
  const params = new URLSearchParams();
  if (zoneId) {
    params.set("zone_id", zoneId);
  }
  const qs = params.toString();
  return requestJson(qs ? `/api/metrics?${qs}` : "/api/metrics");
}

/**
 * Check BTP odd/even and peak-hour legality for a zone and road side.
 */
export function checkCompliance({
  zoneId,
  side = "left",
  simDate = null,
  simTime = null,
}) {
  const params = new URLSearchParams({
    zone_id: zoneId,
    side,
  });
  if (simDate) {
    params.set("sim_date", simDate);
  }
  if (simTime) {
    params.set("sim_time", simTime);
  }
  return requestJson(`/api/compliance/check?${params.toString()}`);
}

/**
 * Fetch RAM-only edge privacy telemetry for the fixed-CCTV feed.
 */
export function fetchVisionStatus() {
  return requestJson("/api/vision/status");
}

/**
 * Fetch recent slot flip events and per-zone occupancy breakdown.
 */
export function fetchAnalytics(zoneId = null) {
  const params = new URLSearchParams();
  if (zoneId) {
    params.set("zone_id", zoneId);
  }
  const qs = params.toString();
  return requestJson(qs ? `/api/analytics?${qs}` : "/api/analytics");
}

/**
 * Create or update an optional multi-vehicle user garage profile.
 */
export function saveUserProfile(profilePayload) {
  return requestJson("/api/users/profile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(profilePayload),
  });
}

/**
 * Fetch a saved user garage profile by email.
 */
export function fetchUserProfile(email) {
  return requestJson(`/api/users/profile/${encodeURIComponent(email.trim().toLowerCase())}`);
}

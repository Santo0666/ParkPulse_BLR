/**
 * ParkPulse BLR — Interactive Map, Vehicle-Fit Radius Search & Dashboard Coordinator
 * Security: Zero innerHTML usage anywhere; all dynamic strings assigned via textContent.
 */

import {
  fetchMetrics,
  fetchSlots,
  fetchVisionStatus,
  fetchZones,
  searchSlots,
} from "./api.js";
import { initCompliance, refreshCompliance } from "./compliance.js";
import { connectSlotsWebSocket } from "./ws.js";

const VEHICLE_FIT_MAP = {
  bike: new Set(["2W", "compact_4w", "suv"]),
  sports_bike: new Set(["2W", "compact_4w", "suv"]),
  compact_car: new Set(["compact_4w", "suv"]),
  suv: new Set(["suv"]),
};

const VEHICLE_LABELS = {
  bike: "Bike",
  sports_bike: "Sports Bike",
  compact_car: "Compact Car",
  suv: "SUV",
};

const SIZE_LABELS = {
  "2W": "2W",
  compact_4w: "Compact 4W",
  suv: "SUV",
};

const SLOT_COLORS = {
  free: { stroke: "#047857", fill: "#10B981" },
  occupied: { stroke: "#B91C1C", fill: "#EF4444" },
  incompatible: { stroke: "#475569", fill: "#94A3B8" },
};

const DEFAULT_ZONE_CENTER = [12.9718, 77.6412];

const state = {
  zoneId: "indiranagar-12th-main",
  vehicleType: "compact_car",
  side: "left",
  simDate: null,
  simTime: null,
  zones: [],
  slotsById: new Map(),
  lastSearch: null,
  lastMetrics: null,
};

let mapInstance = null;
let radiusCircleLayer = null;
let centerMarkerLayer = null;
const slotMarkersById = new Map();
let refreshQueuedTimer = null;

/**
 * Determine if a slot's size_class accommodates the active vehicle_type.
 */
export function isSlotCompatible(slot, vehicleType) {
  const allowed = VEHICLE_FIT_MAP[vehicleType] || VEHICLE_FIT_MAP.compact_car;
  const sizeClass =
    slot.size_class || (slot.vehicle_class === "2W" ? "2W" : "compact_4w");
  return allowed.has(sizeClass);
}

/**
 * Resolve visual state key ('free' | 'occupied' | 'incompatible') for a slot.
 */
export function getSlotVisualState(slot, vehicleType) {
  if (!isSlotCompatible(slot, vehicleType)) {
    return "incompatible";
  }
  return slot.status === "occupied" ? "occupied" : "free";
}

function getActiveZone() {
  return state.zones.find((z) => z.zone_id === state.zoneId) || null;
}

function getZoneSlots(zoneId = state.zoneId) {
  return Array.from(state.slotsById.values())
    .filter((slot) => slot.zone_id === zoneId)
    .sort((a, b) => a.slot_id.localeCompare(b.slot_id));
}

function mergeSlots(incomingSlots) {
  if (!Array.isArray(incomingSlots)) {
    return;
  }
  for (const slot of incomingSlots) {
    if (slot && slot.slot_id) {
      state.slotsById.set(slot.slot_id, slot);
    }
  }
}

function buildSlotPopupElement(slot) {
  const visualState = getSlotVisualState(slot, state.vehicleType);
  const root = document.createElement("div");
  root.className = "pp-popup";

  const titleRow = document.createElement("div");
  titleRow.className = "pp-popup-title";

  const idSpan = document.createElement("span");
  idSpan.textContent = slot.slot_id;
  titleRow.appendChild(idSpan);

  const statusBadge = document.createElement("span");
  statusBadge.className = `pp-popup-status pp-popup-status--${visualState}`;
  if (visualState === "incompatible") {
    statusBadge.textContent = "TOO SMALL";
  } else if (visualState === "occupied") {
    statusBadge.textContent = "OCCUPIED";
  } else {
    statusBadge.textContent = "FREE";
  }
  titleRow.appendChild(statusBadge);
  root.appendChild(titleRow);

  const metaLine = document.createElement("div");
  metaLine.className = "pp-popup-meta";
  const sizeText = SIZE_LABELS[slot.size_class] || slot.size_class || "4W";
  const sideText = slot.side === "right" ? "Right Curb" : "Left Curb";
  const vehicleNote =
    slot.status === "occupied" && slot.vehicle_type
      ? ` · Detected: ${slot.vehicle_type}`
      : "";
  metaLine.textContent = `Bay Size: ${sizeText} · ${sideText}${vehicleNote}`;
  root.appendChild(metaLine);

  if (visualState === "incompatible") {
    const warnLine = document.createElement("div");
    warnLine.className = "pp-popup-meta";
    const activeLabel = VEHICLE_LABELS[state.vehicleType] || state.vehicleType;
    warnLine.textContent = `Incompatible with ${activeLabel} (grayed out).`;
    root.appendChild(warnLine);
  }

  if (slot.partner_shop) {
    const partnerBadge = document.createElement("div");
    partnerBadge.className = "pp-partner-badge";
    partnerBadge.textContent = `Partner Shop · Live Parking Nearby: ${slot.partner_shop}`;
    root.appendChild(partnerBadge);
  }

  const actionsContainer = document.createElement("div");
  actionsContainer.className = "pp-popup-actions";
  actionsContainer.dataset.slotId = slot.slot_id;
  actionsContainer.dataset.zoneId = slot.zone_id;
  actionsContainer.dataset.side = slot.side;
  root.appendChild(actionsContainer);

  document.dispatchEvent(
    new CustomEvent("parkpulse:popup-created", {
      detail: { element: actionsContainer, slot },
    })
  );

  return root;
}

function initLeafletMap(centerCoords) {
  const mapEl = document.getElementById("parking-map");
  const fallbackEl = document.getElementById("map-fallback");

  if (!mapEl) {
    return;
  }

  if (typeof window.L === "undefined") {
    mapEl.hidden = true;
    if (fallbackEl) {
      fallbackEl.hidden = false;
    }
    return;
  }

  const L = window.L;
  mapInstance = L.map(mapEl, {
    center: centerCoords || DEFAULT_ZONE_CENTER,
    zoom: 17,
    zoomControl: true,
  });

  const tileLayer = L.tileLayer(
    "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }
  );

  tileLayer.on("tileerror", (ev) => {
    document.dispatchEvent(
      new CustomEvent("parkpulse:tile-error", { detail: ev })
    );
  });

  tileLayer.addTo(mapInstance);
}

/**
 * Render all loaded slot markers onto the Leaflet map with vehicle-fit coloring.
 */
export function renderSlotsOnMap() {
  if (!mapInstance || typeof window.L === "undefined") {
    return;
  }
  const L = window.L;

  for (const slot of state.slotsById.values()) {
    const visualState = getSlotVisualState(slot, state.vehicleType);
    const palette = SLOT_COLORS[visualState] || SLOT_COLORS.free;
    const isMatched =
      state.lastSearch &&
      Array.isArray(state.lastSearch.matched_slots) &&
      state.lastSearch.matched_slots.some((m) => m.slot_id === slot.slot_id);

    const style = {
      radius: isMatched ? 11 : 9,
      color: palette.stroke,
      weight: isMatched ? 3 : 2,
      fillColor: palette.fill,
      fillOpacity: visualState === "incompatible" ? 0.45 : 0.88,
    };

    const popupEl = buildSlotPopupElement(slot);
    const existing = slotMarkersById.get(slot.slot_id);

    if (existing) {
      existing.setStyle(style);
      existing.setPopupContent(popupEl);
      existing.bringToFront();
    } else {
      const marker = L.circleMarker([slot.lat, slot.lng], style).addTo(
        mapInstance
      );
      marker.bindPopup(popupEl);
      marker.on("click", () => {
        if (slot.side && slot.side !== state.side && slot.zone_id === state.zoneId) {
          state.side = slot.side;
          refreshCompliance(state);
        }
      });
      marker.bringToFront();
      slotMarkersById.set(slot.slot_id, marker);
    }
  }
}

/**
 * Draw or update the translucent progressive search radius circle on the map.
 */
export function updateSearchCircle(center, radiusMeters) {
  if (!mapInstance || typeof window.L === "undefined") {
    return;
  }
  const L = window.L;

  if (radiusCircleLayer) {
    radiusCircleLayer.setLatLng(center);
    radiusCircleLayer.setRadius(radiusMeters);
    radiusCircleLayer.bringToBack();
  } else {
    radiusCircleLayer = L.circle(center, {
      radius: radiusMeters,
      color: "#2563EB",
      weight: 2,
      dashArray: "6 4",
      fillColor: "#2563EB",
      fillOpacity: 0.12,
      interactive: false,
    }).addTo(mapInstance);
    radiusCircleLayer.bringToBack();
  }

  if (centerMarkerLayer) {
    centerMarkerLayer.setLatLng(center);
  } else {
    centerMarkerLayer = L.circleMarker(center, {
      radius: 5,
      color: "#0F172A",
      weight: 2,
      fillColor: "#2563EB",
      fillOpacity: 1,
      interactive: false,
    }).addTo(mapInstance);
  }
}

function renderSlotPills() {
  const grid = document.getElementById("slot-pills-grid");
  const zoneTag = document.getElementById("slot-pills-zone-tag");
  if (!grid) {
    return;
  }

  const activeZone = getActiveZone();
  if (zoneTag) {
    zoneTag.textContent = activeZone ? activeZone.name : state.zoneId;
  }

  const zoneSlots = getZoneSlots(state.zoneId);
  const fragment = document.createDocumentFragment();

  for (const slot of zoneSlots) {
    const visualState = getSlotVisualState(slot, state.vehicleType);
    const pill = document.createElement("div");
    pill.className = `slot-pill slot-pill--${visualState}`;
    pill.dataset.slotId = slot.slot_id;

    const topRow = document.createElement("div");
    topRow.className = "slot-pill-top";

    const idSpan = document.createElement("span");
    idSpan.className = "slot-pill-id";
    idSpan.textContent = slot.slot_id;
    topRow.appendChild(idSpan);

    const sizeSpan = document.createElement("span");
    sizeSpan.className = "slot-size-tag";
    sizeSpan.textContent = SIZE_LABELS[slot.size_class] || slot.size_class;
    topRow.appendChild(sizeSpan);
    pill.appendChild(topRow);

    const statusLine = document.createElement("div");
    statusLine.className = "slot-pill-status";
    if (visualState === "incompatible") {
      statusLine.textContent = "[--] TOO SMALL";
    } else if (visualState === "occupied") {
      statusLine.textContent = "[X] OCCUPIED";
    } else {
      statusLine.textContent = "[OK] FREE";
    }
    pill.appendChild(statusLine);

    const shopLine = document.createElement("div");
    shopLine.className = "slot-pill-shop";
    shopLine.textContent = slot.partner_shop
      ? `${slot.partner_shop} · ${slot.side.toUpperCase()}`
      : `${slot.side.toUpperCase()} curb`;
    pill.appendChild(shopLine);

    fragment.appendChild(pill);
  }

  grid.replaceChildren(fragment);
}

function renderMetricsKpis(metrics) {
  if (!metrics) {
    return;
  }
  state.lastMetrics = metrics;

  const freeEl = document.getElementById("kpi-free-slots");
  const freeSubEl = document.getElementById("kpi-free-sub");
  const minsEl = document.getElementById("kpi-cruising-mins");
  const minsSubEl = document.getElementById("kpi-cruising-sub");
  const co2El = document.getElementById("kpi-co2-saved");

  if (freeEl) {
    freeEl.textContent = `${metrics.free_slots} / ${metrics.total_slots}`;
  }
  if (freeSubEl) {
    freeSubEl.textContent = `${metrics.occupancy_pct}% occupied · ${metrics.occupied_slots} taken`;
  }
  if (minsEl) {
    minsEl.textContent = `${metrics.cruising_mins_saved} min`;
  }
  if (minsSubEl) {
    minsSubEl.textContent = `${metrics.flips_today} live flips logged today`;
  }
  if (co2El) {
    co2El.textContent = `${metrics.co2_kg_saved} kg`;
  }
}

function renderSearchResults(searchPayload) {
  if (!searchPayload) {
    return;
  }
  state.lastSearch = searchPayload;

  const radiusEl = document.getElementById("kpi-search-radius");
  const radiusSubEl = document.getElementById("kpi-radius-sub");
  const summaryEl = document.getElementById("search-summary-text");
  const partnerBar = document.getElementById("partner-shops-bar");

  const radiusM = Number(searchPayload.radius_used_m || 50);
  const matched = Array.isArray(searchPayload.matched_slots)
    ? searchPayload.matched_slots
    : [];
  const vehicleLabel =
    VEHICLE_LABELS[state.vehicleType] || state.vehicleType;

  if (radiusEl) {
    radiusEl.textContent = `${radiusM}m`;
  }
  if (radiusSubEl) {
    if (matched.length > 0) {
      radiusSubEl.textContent = `${matched.length} compatible legal slot(s) for ${vehicleLabel}`;
    } else {
      radiusSubEl.textContent = `Expanded to ${radiusM}m · 0 BTP-legal slots right now`;
    }
  }

  if (summaryEl) {
    if (matched.length > 0) {
      const closest = matched[0];
      summaryEl.textContent = `Radius ${radiusM}m (${vehicleLabel}): ${matched.length} legal bay(s) · Nearest ${closest.slot_id} (${closest.distance_m}m)`;
    } else {
      summaryEl.textContent = `Radius ${radiusM}m (${vehicleLabel}): 0 BTP-legal compatible bays open right now`;
    }
  }

  if (partnerBar) {
    const shops = Array.isArray(searchPayload.partner_shops_nearby)
      ? searchPayload.partner_shops_nearby
      : [];
    const frag = document.createDocumentFragment();
    for (const shop of shops) {
      const chip = document.createElement("span");
      chip.className = "partner-chip";
      chip.textContent = `Partner Shop · Live Parking Nearby: ${shop}`;
      frag.appendChild(chip);
    }
    partnerBar.replaceChildren(frag);
  }

  const activeZone = getActiveZone();
  const center = activeZone ? activeZone.center : DEFAULT_ZONE_CENTER;
  updateSearchCircle(center, radiusM);
  renderSlotsOnMap();
}

function updateVehicleButtons(vehicleType) {
  const buttons = document.querySelectorAll("#vehicle-selector .vehicle-btn");
  buttons.forEach((btn) => {
    const isActive = btn.dataset.vehicle === vehicleType;
    btn.classList.toggle("is-active", isActive);
    btn.setAttribute("aria-pressed", isActive ? "true" : "false");
  });
}

function updateWsStatusPill(status) {
  const pill = document.getElementById("ws-status-pill");
  const text = document.getElementById("ws-status-text");
  if (!pill || !text) {
    return;
  }
  const isLive = status === "live";
  pill.classList.toggle("ws-pill-live", isLive);
  pill.classList.toggle("ws-pill-reconnecting", !isLive);
  text.textContent = isLive ? "LIVE" : "RECONNECTING";
}

async function refreshVisionTelemetry() {
  try {
    const status = await fetchVisionStatus();
    const interval = Number(status.sample_interval_sec ?? 15);
    const intervalLabel = Number.isInteger(interval)
      ? `${interval}s`
      : `${interval.toFixed(1)}s`;
    const diskBytes = Number(status.disk_storage_bytes ?? 0);

    const headerBadge = document.getElementById("privacy-badge");
    if (headerBadge) {
      headerBadge.textContent = `${intervalLabel} Edge Sample · 0 Frames Stored`;
    }

    const panelPill = document.getElementById("vision-telemetry-pill");
    if (panelPill) {
      const liveText = status.has_live_frame ? "LIVE STREAM" : "STANDBY";
      panelPill.textContent = `${intervalLabel} Sample · ${diskBytes}B Disk · ${liveText}`;
    }

    document.dispatchEvent(
      new CustomEvent("parkpulse:vision-status", { detail: status })
    );
  } catch {
    // Keep existing privacy badge text if telemetry endpoint is temporarily unreachable.
  }
}

export async function refreshSearch() {
  const activeZone = getActiveZone();
  const center = activeZone ? activeZone.center : DEFAULT_ZONE_CENTER;

  try {
    const searchPayload = await searchSlots({
      lat: center[0],
      lng: center[1],
      vehicleType: state.vehicleType,
      simDate: state.simDate,
      simTime: state.simTime,
    });
    renderSearchResults(searchPayload);
    return searchPayload;
  } catch {
    return null;
  }
}

async function refreshZoneMetrics() {
  try {
    const metrics = await fetchMetrics(state.zoneId);
    renderMetricsKpis(metrics);
    return metrics;
  } catch {
    return null;
  }
}

function scheduleLiveRefresh() {
  if (refreshQueuedTimer !== null) {
    return;
  }
  refreshQueuedTimer = window.setTimeout(async () => {
    refreshQueuedTimer = null;
    renderSlotPills();
    await Promise.all([refreshSearch(), refreshZoneMetrics()]);
  }, 150);
}

export async function setVehicleType(vehicleType) {
  if (!VEHICLE_FIT_MAP[vehicleType]) {
    return;
  }
  state.vehicleType = vehicleType;
  updateVehicleButtons(vehicleType);
  renderSlotPills();
  renderSlotsOnMap();
  await refreshSearch();
}

export async function setZone(zoneId) {
  state.zoneId = zoneId;
  const select = document.getElementById("zone-select");
  if (select && select.value !== zoneId) {
    select.value = zoneId;
  }

  const activeZone = getActiveZone();
  const overlayTag = document.getElementById("cctv-overlay-tag");
  if (overlayTag && activeZone) {
    overlayTag.textContent = `${activeZone.name.toUpperCase()} · 0 FRAMES STORED · DVR ARCHIVE: OFF`;
  }

  if (mapInstance && activeZone) {
    mapInstance.setView(activeZone.center, 17, { animate: true });
  }

  renderSlotPills();
  renderSlotsOnMap();
  await Promise.all([
    refreshSearch(),
    refreshZoneMetrics(),
    refreshCompliance(state),
  ]);
}

function populateZoneSelector(zones) {
  const select = document.getElementById("zone-select");
  if (!select || !Array.isArray(zones) || zones.length === 0) {
    return;
  }
  const frag = document.createDocumentFragment();
  for (const zone of zones) {
    const opt = document.createElement("option");
    opt.value = zone.zone_id;
    opt.textContent = zone.name;
    frag.appendChild(opt);
  }
  select.replaceChildren(frag);
  select.value = state.zoneId;
}

function handleWebSocketMessage(payload) {
  if (!payload || payload.type !== "slot_update") {
    return;
  }

  if (Array.isArray(payload.slots)) {
    mergeSlots(payload.slots);
  }

  if (payload.zone_id === state.zoneId && payload.metrics) {
    renderMetricsKpis(payload.metrics);
  } else {
    refreshZoneMetrics();
  }

  renderSlotPills();
  scheduleLiveRefresh();

  document.dispatchEvent(
    new CustomEvent("parkpulse:slot-update", { detail: payload })
  );
}

function bindHeaderControls() {
  const zoneSelect = document.getElementById("zone-select");
  if (zoneSelect) {
    zoneSelect.addEventListener("change", (ev) => {
      setZone(ev.target.value);
    });
  }

  const vehicleButtons = document.querySelectorAll(
    "#vehicle-selector .vehicle-btn"
  );
  vehicleButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const vt = btn.dataset.vehicle;
      if (vt) {
        setVehicleType(vt);
      }
    });
  });

  const garageBtn = document.getElementById("garage-btn");
  if (garageBtn) {
    garageBtn.addEventListener("click", () => {
      document.dispatchEvent(new CustomEvent("parkpulse:open-garage"));
    });
  }
}

async function bootstrapDashboard() {
  bindHeaderControls();
  updateVehicleButtons(state.vehicleType);

  let zones = [];
  let slots = [];
  let metrics = null;

  try {
    [zones, slots, metrics] = await Promise.all([
      fetchZones(),
      fetchSlots(),
      fetchMetrics(state.zoneId),
    ]);
  } catch {
    zones = [];
    slots = [];
  }

  state.zones = zones;
  populateZoneSelector(zones);
  mergeSlots(slots);

  const activeZone = getActiveZone();
  initLeafletMap(activeZone ? activeZone.center : DEFAULT_ZONE_CENTER);

  if (metrics) {
    renderMetricsKpis(metrics);
  }

  renderSlotPills();
  renderSlotsOnMap();

  await Promise.all([
    refreshSearch(),
    refreshVisionTelemetry(),
    initCompliance(
      () => state,
      async (newSide) => {
        state.side = newSide;
        await refreshCompliance(state);
      }
    ),
  ]);

  connectSlotsWebSocket({
    onMessage: handleWebSocketMessage,
    onStatusChange: updateWsStatusPill,
  });

  window.setInterval(refreshVisionTelemetry, 5000);
}

// Expose shared state and safe hooks for Wave 2 modules (Prompts 5, 6, 7).
window.ParkPulseState = state;
window.ParkPulseApp = {
  getState: () => state,
  setZone,
  setSide: async (newSide) => {
    if (newSide !== "left" && newSide !== "right") {
      return;
    }
    state.side = newSide;
    await refreshCompliance(state);
  },
  setVehicleType,
  refreshSearch,
  refreshMetrics: refreshZoneMetrics,
  refreshCompliance: () => refreshCompliance(state),
  renderSlotsOnMap,
  renderSlotPills,
  setSimClock: async (simDate, simTime) => {
    state.simDate = simDate;
    state.simTime = simTime;
    await Promise.all([refreshSearch(), refreshCompliance(state)]);
    document.dispatchEvent(
      new CustomEvent("parkpulse:sim-clock-change", {
        detail: { simDate, simTime },
      })
    );
  },
};

document.addEventListener("DOMContentLoaded", bootstrapDashboard);

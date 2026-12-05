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
let offlineSchematicMode = false;
let tileErrorCount = 0;
let schematicTriggerReason = "manual";
let selectedSchematicSlotId = null;

const SVG_NS = "http://www.w3.org/2000/svg";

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

  if (!mapEl) {
    return;
  }

  if (typeof window.L === "undefined") {
    setOfflineSchematicMode(true, { reason: "leaflet_missing" });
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

  tileLayer.on("tileload", () => {
    tileErrorCount = 0;
  });

  tileLayer.on("tileerror", (ev) => {
    tileErrorCount += 1;
    document.dispatchEvent(
      new CustomEvent("parkpulse:tile-error", {
        detail: { ...(ev || {}), count: tileErrorCount },
      })
    );
    if (!offlineSchematicMode && tileErrorCount >= 3) {
      setOfflineSchematicMode(true, { reason: "tileerror" });
    }
  });

  tileLayer.addTo(mapInstance);
}

function updateMapModeButton() {
  const btn = document.getElementById("offline-schematic-toggle");
  const statusTag = document.getElementById("map-mode-auto-tag");
  if (btn) {
    btn.classList.toggle("is-active", offlineSchematicMode);
    btn.setAttribute("aria-pressed", offlineSchematicMode ? "true" : "false");
    btn.textContent = offlineSchematicMode
      ? "Offline Schematic: ON"
      : "Offline Schematic Mode";
    btn.title = offlineSchematicMode
      ? "Switch back to live Leaflet OpenStreetMap view"
      : "Switch to Offline Bengaluru Street Schematic view";
  }
  if (statusTag) {
    const showAuto =
      offlineSchematicMode &&
      (schematicTriggerReason === "tileerror" ||
        schematicTriggerReason === "leaflet_missing");
    statusTag.hidden = !showAuto;
    statusTag.textContent =
      schematicTriggerReason === "tileerror"
        ? "Auto Fallback (3+ tile errors)"
        : "Offline Fallback";
  }
}

function initMapModeToggle() {
  const slot = document.getElementById("map-mode-slot");
  if (!slot || document.getElementById("offline-schematic-toggle")) {
    return;
  }

  const btn = document.createElement("button");
  btn.type = "button";
  btn.id = "offline-schematic-toggle";
  btn.className = "map-mode-btn";
  btn.setAttribute("aria-pressed", "false");
  btn.textContent = "Offline Schematic Mode";
  btn.addEventListener("click", () => {
    setOfflineSchematicMode(!offlineSchematicMode, { reason: "manual" });
  });

  const autoTag = document.createElement("span");
  autoTag.id = "map-mode-auto-tag";
  autoTag.className = "map-mode-auto-tag";
  autoTag.hidden = true;

  slot.replaceChildren(btn, autoTag);
  updateMapModeButton();
}

function createSvgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, val] of Object.entries(attrs)) {
    el.setAttribute(key, String(val));
  }
  return el;
}

function buildSchematicSvg(activeZone, radiusMeters, matchedCount) {
  const svg = createSvgEl("svg", {
    class: "schematic-svg",
    viewBox: "0 0 600 132",
    role: "img",
    "aria-label": `${activeZone ? activeZone.name : "Bengaluru"} street carriageway schematic`,
  });

  // Asphalt roadway band
  svg.appendChild(
    createSvgEl("rect", {
      x: 0,
      y: 0,
      width: 600,
      height: 132,
      rx: 10,
      fill: "#1E293B",
    })
  );

  // Curb edges
  svg.appendChild(
    createSvgEl("line", {
      x1: 10,
      y1: 6,
      x2: 590,
      y2: 6,
      stroke: "#94A3B8",
      "stroke-width": 2,
    })
  );
  svg.appendChild(
    createSvgEl("line", {
      x1: 10,
      y1: 126,
      x2: 590,
      y2: 126,
      stroke: "#94A3B8",
      "stroke-width": 2,
    })
  );

  // Dashed lane divider
  svg.appendChild(
    createSvgEl("line", {
      x1: 16,
      y1: 66,
      x2: 584,
      y2: 66,
      stroke: "#64748B",
      "stroke-width": 2,
      "stroke-dasharray": "12 10",
    })
  );

  // Progressive Search Radius SVG ring (scales 50m -> 100m -> 150m+)
  const normalizedScale = Math.min(1.0, Math.max(0.28, radiusMeters / 200));
  const rx = Math.round(70 + normalizedScale * 195);
  const ry = Math.round(28 + normalizedScale * 30);

  svg.appendChild(
    createSvgEl("ellipse", {
      cx: 300,
      cy: 66,
      rx,
      ry,
      fill: "rgba(37, 99, 235, 0.18)",
      stroke: "#60A5FA",
      "stroke-width": 2,
      "stroke-dasharray": "6 4",
    })
  );

  // Destination center pin
  svg.appendChild(
    createSvgEl("circle", {
      cx: 300,
      cy: 66,
      r: 7,
      fill: "#2563EB",
      stroke: "#F8FAFC",
      "stroke-width": 2,
    })
  );

  const roadLabel = createSvgEl("text", {
    x: 300,
    y: 26,
    "text-anchor": "middle",
    fill: "#CBD5E1",
    "font-size": 11,
    "font-weight": 700,
  });
  roadLabel.textContent = `${(activeZone ? activeZone.name : state.zoneId).toUpperCase()} · CARRIAGEWAY`;
  svg.appendChild(roadLabel);

  const radiusLabel = createSvgEl("text", {
    x: 300,
    y: 112,
    "text-anchor": "middle",
    fill: "#93C5FD",
    "font-size": 11,
    "font-weight": 700,
  });
  radiusLabel.textContent = `SEARCH RADIUS: ${radiusMeters}m (${matchedCount} legal match${matchedCount === 1 ? "" : "es"})`;
  svg.appendChild(radiusLabel);

  return svg;
}

function buildSchematicSlotButton(slot, matchedIds) {
  const visualState = getSlotVisualState(slot, state.vehicleType);
  const isMatched = matchedIds.has(slot.slot_id);
  const isSelected = selectedSchematicSlotId === slot.slot_id;

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = `schematic-slot-btn schematic-slot-btn--${visualState}`;
  if (isMatched) {
    btn.classList.add("is-matched");
  }
  if (isSelected) {
    btn.classList.add("is-selected");
  }
  btn.dataset.slotId = slot.slot_id;
  btn.dataset.side = slot.side;

  const top = document.createElement("div");
  top.className = "schematic-slot-top";

  const idSpan = document.createElement("span");
  idSpan.className = "schematic-slot-id";
  idSpan.textContent = slot.slot_id;

  const sizeSpan = document.createElement("span");
  sizeSpan.className = "schematic-slot-size";
  sizeSpan.textContent = SIZE_LABELS[slot.size_class] || slot.size_class || "4W";
  top.append(idSpan, sizeSpan);

  const statusLine = document.createElement("div");
  statusLine.className = "schematic-slot-status";
  if (visualState === "incompatible") {
    statusLine.textContent = "[--] TOO SMALL";
  } else if (visualState === "occupied") {
    statusLine.textContent = "[X] OCCUPIED";
  } else {
    statusLine.textContent = "[OK] FREE";
  }

  const shopLine = document.createElement("div");
  shopLine.className = "schematic-slot-shop";
  shopLine.textContent = slot.partner_shop || `${slot.side.toUpperCase()} curb`;

  btn.append(top, statusLine, shopLine);

  btn.addEventListener("click", async () => {
    selectedSchematicSlotId = slot.slot_id;
    if (slot.side && slot.side !== state.side && slot.zone_id === state.zoneId) {
      state.side = slot.side;
      await refreshCompliance(state);
    }
    renderOfflineSchematic();
  });

  return btn;
}

function buildSchematicDetailCard(slot) {
  const card = document.createElement("div");
  card.className = "schematic-detail-card";

  const header = document.createElement("div");
  header.className = "schematic-detail-header";

  const titleWrap = document.createElement("div");
  titleWrap.className = "schematic-detail-title-wrap";

  const visualState = getSlotVisualState(slot, state.vehicleType);
  const idEl = document.createElement("strong");
  idEl.className = "schematic-detail-id";
  idEl.textContent = slot.slot_id;

  const badgeEl = document.createElement("span");
  badgeEl.className = `pp-popup-status pp-popup-status--${visualState}`;
  badgeEl.textContent =
    visualState === "incompatible"
      ? "TOO SMALL"
      : visualState === "occupied"
        ? "OCCUPIED"
        : "FREE";

  const metaEl = document.createElement("span");
  metaEl.className = "schematic-detail-meta";
  const sizeText = SIZE_LABELS[slot.size_class] || slot.size_class || "4W";
  const sideText = slot.side === "right" ? "Right Curb" : "Left Curb";
  metaEl.textContent = `${sizeText} · ${sideText}`;

  titleWrap.append(idEl, badgeEl, metaEl);

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "schematic-detail-close";
  closeBtn.setAttribute("aria-label", "Close slot details");
  closeBtn.textContent = "×";
  closeBtn.addEventListener("click", () => {
    selectedSchematicSlotId = null;
    renderOfflineSchematic();
  });

  header.append(titleWrap, closeBtn);
  card.appendChild(header);

  if (slot.partner_shop) {
    const partnerBadge = document.createElement("div");
    partnerBadge.className = "pp-partner-badge";
    partnerBadge.textContent = `Partner Shop · Live Parking Nearby: ${slot.partner_shop}`;
    card.appendChild(partnerBadge);
  }

  const actionsContainer = document.createElement("div");
  actionsContainer.className = "pp-popup-actions";
  actionsContainer.dataset.slotId = slot.slot_id;
  actionsContainer.dataset.zoneId = slot.zone_id;
  actionsContainer.dataset.side = slot.side;
  card.appendChild(actionsContainer);

  document.dispatchEvent(
    new CustomEvent("parkpulse:popup-created", {
      detail: { element: actionsContainer, slot },
    })
  );

  return card;
}

export function renderOfflineSchematic() {
  const fallbackEl = document.getElementById("map-fallback");
  if (!fallbackEl) {
    return;
  }

  const activeZone = getActiveZone();
  const zoneSlots = getZoneSlots(state.zoneId);
  const leftSlots = zoneSlots.filter((s) => s.side === "left");
  const rightSlots = zoneSlots.filter((s) => s.side === "right");
  const radiusM = Number((state.lastSearch && state.lastSearch.radius_used_m) || 50);
  const matchedList =
    state.lastSearch && Array.isArray(state.lastSearch.matched_slots)
      ? state.lastSearch.matched_slots
      : [];
  const matchedIds = new Set(matchedList.map((m) => m.slot_id));

  const shell = document.createElement("div");
  shell.className = "schematic-shell";

  // Top Header inside schematic
  const topBar = document.createElement("div");
  topBar.className = "schematic-header";

  const titleWrap = document.createElement("div");
  titleWrap.className = "schematic-title-wrap";
  const roadTitle = document.createElement("strong");
  roadTitle.className = "schematic-road-title";
  roadTitle.textContent = activeZone
    ? `${activeZone.name} · Offline Street Schematic`
    : `${state.zoneId} · Offline Street Schematic`;

  const subTitle = document.createElement("span");
  subTitle.className = "schematic-road-sub";
  subTitle.textContent =
    schematicTriggerReason === "tileerror"
      ? "Auto-activated after 3+ map tile errors · WebSocket live sync active"
      : "Zero-Wi-Fi schematic · All 6 bays sync live via WebSocket";
  titleWrap.append(roadTitle, subTitle);

  const radiusBadge = document.createElement("span");
  radiusBadge.id = "schematic-radius-badge";
  radiusBadge.className = "schematic-radius-badge";
  radiusBadge.textContent = `Active Radius: ${radiusM}m`;

  topBar.append(titleWrap, radiusBadge);
  shell.appendChild(topBar);

  // Left Curb Row
  const leftSection = document.createElement("div");
  leftSection.className = "schematic-curb-section";
  const leftLabel = document.createElement("div");
  leftLabel.className = "schematic-curb-label";
  leftLabel.textContent = "LEFT CURB (Odd Dates / Side A)";
  const leftRow = document.createElement("div");
  leftRow.className = "schematic-curb-row";
  for (const slot of leftSlots) {
    leftRow.appendChild(buildSchematicSlotButton(slot, matchedIds));
  }
  leftSection.append(leftLabel, leftRow);
  shell.appendChild(leftSection);

  // SVG Carriageway + Progressive Search Circle
  const stage = document.createElement("div");
  stage.className = "schematic-stage";
  stage.appendChild(buildSchematicSvg(activeZone, radiusM, matchedList.length));
  shell.appendChild(stage);

  // Right Curb Row
  const rightSection = document.createElement("div");
  rightSection.className = "schematic-curb-section";
  const rightLabel = document.createElement("div");
  rightLabel.className = "schematic-curb-label";
  rightLabel.textContent = "RIGHT CURB (Even Dates / Side B)";
  const rightRow = document.createElement("div");
  rightRow.className = "schematic-curb-row";
  for (const slot of rightSlots) {
    rightRow.appendChild(buildSchematicSlotButton(slot, matchedIds));
  }
  rightSection.append(rightLabel, rightRow);
  shell.appendChild(rightSection);

  // Selected slot detail + "I Parked Here" action card
  const selectedSlot = selectedSchematicSlotId
    ? zoneSlots.find((s) => s.slot_id === selectedSchematicSlotId) || null
    : null;

  if (selectedSlot) {
    shell.appendChild(buildSchematicDetailCard(selectedSlot));
  } else {
    const hint = document.createElement("div");
    hint.className = "schematic-hint";
    hint.textContent =
      "Tap any curbside bay above to inspect its Partner Shop or click 'I Parked Here'.";
    shell.appendChild(hint);
  }

  fallbackEl.replaceChildren(shell);
}

export function setOfflineSchematicMode(enabled, options = {}) {
  const mapEl = document.getElementById("parking-map");
  const fallbackEl = document.getElementById("map-fallback");

  offlineSchematicMode = Boolean(enabled);
  if (offlineSchematicMode) {
    schematicTriggerReason = options.reason || "manual";
  } else {
    tileErrorCount = 0;
    schematicTriggerReason = "manual";
  }

  if (mapEl) {
    mapEl.hidden = offlineSchematicMode;
  }
  if (fallbackEl) {
    fallbackEl.hidden = !offlineSchematicMode;
  }

  updateMapModeButton();

  if (offlineSchematicMode) {
    renderOfflineSchematic();
  } else if (mapInstance) {
    window.setTimeout(() => {
      mapInstance.invalidateSize();
    }, 50);
  }

  document.dispatchEvent(
    new CustomEvent("parkpulse:map-mode-change", {
      detail: {
        offlineSchematicMode,
        reason: schematicTriggerReason,
      },
    })
  );
}

/**
 * Render all loaded slot markers onto the Leaflet map with vehicle-fit coloring.
 */
export function renderSlotsOnMap() {
  if (offlineSchematicMode) {
    renderOfflineSchematic();
  }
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
  if (offlineSchematicMode) {
    renderOfflineSchematic();
  }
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

  selectedSchematicSlotId = null;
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
  initMapModeToggle();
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
  setOfflineSchematicMode,
  isOfflineSchematicMode: () => offlineSchematicMode,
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

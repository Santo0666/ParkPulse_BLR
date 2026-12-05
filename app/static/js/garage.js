/**
 * ParkPulse BLR — Optional "My Garage" Multi-Vehicle Modal & Live Telemetry Log
 * Uses safe DOM creation + textContent only (never innerHTML with API strings).
 */

import { fetchAnalytics, fetchUserProfile, saveUserProfile } from "/js/api.js";

const STORAGE_EMAIL_KEY = "parkpulse_garage_email";

const VEHICLE_TYPE_OPTIONS = [
  { value: "bike", label: "Bike (2W)" },
  { value: "sports_bike", label: "Sports Bike (2W)" },
  { value: "compact_car", label: "Compact Car (4W)" },
  { value: "suv", label: "SUV (4W)" },
];

let currentProfile = null;
let modalDraftVehicles = [
  { label: "Royal Enfield (Bike)", vehicle_type: "bike" },
  { label: "Creta (SUV)", vehicle_type: "suv" },
];
let telemetryRefreshTimer = null;

function getActiveZoneId() {
  if (window.ParkPulseApp && typeof window.ParkPulseApp.getState === "function") {
    return window.ParkPulseApp.getState().zoneId || null;
  }
  const sel = document.getElementById("zone-select");
  return sel ? sel.value : null;
}

function formatIstTime(isoString) {
  if (!isoString || typeof isoString !== "string") {
    return "--:--:--";
  }
  const timePart = isoString.split("T")[1];
  if (!timePart) {
    return isoString;
  }
  return timePart.slice(0, 8);
}

/* =====================================================================
 * LIVE TELEMETRY LOG CARD (#telemetry-slot)
 * ===================================================================== */

function ensureTelemetryCardShell() {
  const slot = document.getElementById("telemetry-slot");
  if (!slot) {
    return null;
  }
  let card = document.getElementById("telemetry-card");
  if (card) {
    return card;
  }

  card = document.createElement("article");
  card.id = "telemetry-card";
  card.className = "panel-card";

  const header = document.createElement("header");
  header.className = "panel-header";

  const titleGroup = document.createElement("div");
  titleGroup.className = "panel-title-group";

  const title = document.createElement("h2");
  title.className = "panel-title";
  title.textContent = "Live Telemetry Log";

  const subtitle = document.createElement("p");
  subtitle.className = "panel-subtitle";
  subtitle.textContent =
    "Latest 6 anonymous JSON slot transitions · Zero faces or plates stored";

  titleGroup.append(title, subtitle);

  const zoneBreakdownWrap = document.createElement("div");
  zoneBreakdownWrap.id = "telemetry-zone-breakdown";
  zoneBreakdownWrap.className = "telemetry-zone-breakdown";

  header.append(titleGroup, zoneBreakdownWrap);

  const body = document.createElement("div");
  body.className = "panel-body";

  const list = document.createElement("ul");
  list.id = "telemetry-log-list";
  list.className = "telemetry-log-list";
  list.setAttribute("aria-live", "polite");

  body.appendChild(list);
  card.append(header, body);
  slot.replaceChildren(card);
  return card;
}

function renderTelemetry(analytics) {
  ensureTelemetryCardShell();
  const breakdownEl = document.getElementById("telemetry-zone-breakdown");
  const listEl = document.getElementById("telemetry-log-list");
  if (!breakdownEl || !listEl || !analytics) {
    return;
  }

  const breakdownFrag = document.createDocumentFragment();
  const zones = Array.isArray(analytics.zone_breakdown)
    ? analytics.zone_breakdown
    : [];
  for (const z of zones) {
    const pill = document.createElement("span");
    pill.className = "parity-pill";
    pill.textContent = `${z.zone_name}: ${z.free_slots}/${z.total_slots} free (${z.occupancy_pct}%)`;
    breakdownFrag.appendChild(pill);
  }
  breakdownEl.replaceChildren(breakdownFrag);

  const events = Array.isArray(analytics.recent_events)
    ? analytics.recent_events.slice(0, 6)
    : [];

  if (events.length === 0) {
    const emptyLi = document.createElement("li");
    emptyLi.className = "telemetry-empty";
    emptyLi.textContent =
      "No slot transitions logged yet today. Live flips from CCTV/mock streamer appear here automatically.";
    listEl.replaceChildren(emptyLi);
    return;
  }

  const frag = document.createDocumentFragment();
  for (const ev of events) {
    const li = document.createElement("li");
    li.className = "telemetry-log-item";

    const mainText = document.createElement("span");
    mainText.className = "telemetry-log-text";
    const confPct = Math.round(Number(ev.confidence || 0) * 100);
    const statusUpper = String(ev.new_status || "").toUpperCase();
    mainText.textContent = `${formatIstTime(ev.occurred_at)} · ${ev.slot_id} -> ${statusUpper} (${confPct}%)`;

    const badge = document.createElement("span");
    badge.className =
      ev.new_status === "free"
        ? "telemetry-badge telemetry-badge--free"
        : "telemetry-badge telemetry-badge--occupied";
    badge.textContent = statusUpper;

    li.append(mainText, badge);
    frag.appendChild(li);
  }
  listEl.replaceChildren(frag);
}

export async function refreshTelemetry() {
  try {
    const zoneId = getActiveZoneId();
    const data = await fetchAnalytics(zoneId);
    renderTelemetry(data);
  } catch {
    // Keep existing telemetry entries if request fails transiently.
  }
}

function scheduleTelemetryRefresh() {
  if (telemetryRefreshTimer !== null) {
    return;
  }
  telemetryRefreshTimer = window.setTimeout(async () => {
    telemetryRefreshTimer = null;
    await refreshTelemetry();
  }, 200);
}

/* =====================================================================
 * OPTIONAL "MY GARAGE" MODAL & QUICK-SWITCH DROPDOWN
 * ===================================================================== */

function renderQuickSwitch(profile) {
  const slot = document.getElementById("garage-quick-switch");
  if (!slot) {
    return;
  }
  const vehicles =
    profile && Array.isArray(profile.vehicles) ? profile.vehicles : [];
  if (vehicles.length === 0) {
    slot.replaceChildren();
    return;
  }

  const select = document.createElement("select");
  select.id = "garage-vehicle-select";
  select.className = "garage-quick-select";
  select.setAttribute("aria-label", "Quick-switch saved garage vehicle");

  const activeVehicle =
    window.ParkPulseApp && typeof window.ParkPulseApp.getState === "function"
      ? window.ParkPulseApp.getState().vehicleType
      : "compact_car";

  let matchedExisting = false;
  for (const v of vehicles) {
    const opt = document.createElement("option");
    opt.value = v.vehicle_type;
    opt.textContent = v.label;
    if (!matchedExisting && v.vehicle_type === activeVehicle) {
      opt.selected = true;
      matchedExisting = true;
    }
    select.appendChild(opt);
  }

  select.addEventListener("change", () => {
    if (
      window.ParkPulseApp &&
      typeof window.ParkPulseApp.setVehicleType === "function"
    ) {
      window.ParkPulseApp.setVehicleType(select.value);
    }
  });

  slot.replaceChildren(select);
}

function closeGarageModal() {
  const modalSlot = document.getElementById("garage-modal-slot");
  if (modalSlot) {
    modalSlot.replaceChildren();
  }
}

function renderVehicleRows(container) {
  const frag = document.createDocumentFragment();
  modalDraftVehicles.forEach((v, idx) => {
    const row = document.createElement("div");
    row.className = "garage-vehicle-row";

    const labelInput = document.createElement("input");
    labelInput.type = "text";
    labelInput.className = "garage-input";
    labelInput.placeholder = "e.g. Royal Enfield (Bike)";
    labelInput.value = v.label;
    labelInput.maxLength = 64;
    labelInput.required = true;
    labelInput.addEventListener("input", () => {
      modalDraftVehicles[idx].label = labelInput.value;
    });

    const typeSelect = document.createElement("select");
    typeSelect.className = "garage-select";
    for (const optDef of VEHICLE_TYPE_OPTIONS) {
      const opt = document.createElement("option");
      opt.value = optDef.value;
      opt.textContent = optDef.label;
      if (optDef.value === v.vehicle_type) {
        opt.selected = true;
      }
      typeSelect.appendChild(opt);
    }
    typeSelect.addEventListener("change", () => {
      modalDraftVehicles[idx].vehicle_type = typeSelect.value;
    });

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "garage-remove-btn";
    removeBtn.textContent = "Remove";
    removeBtn.disabled = modalDraftVehicles.length <= 1;
    removeBtn.addEventListener("click", () => {
      modalDraftVehicles.splice(idx, 1);
      renderVehicleRows(container);
    });

    row.append(labelInput, typeSelect, removeBtn);
    frag.appendChild(row);
  });
  container.replaceChildren(frag);
}

function openGarageModal() {
  const modalSlot = document.getElementById("garage-modal-slot");
  if (!modalSlot) {
    return;
  }

  if (currentProfile && Array.isArray(currentProfile.vehicles) && currentProfile.vehicles.length > 0) {
    modalDraftVehicles = currentProfile.vehicles.map((v) => ({
      label: v.label,
      vehicle_type: v.vehicle_type,
    }));
  }

  const backdrop = document.createElement("div");
  backdrop.className = "garage-modal-backdrop";
  backdrop.setAttribute("role", "dialog");
  backdrop.setAttribute("aria-modal", "true");
  backdrop.setAttribute("aria-labelledby", "garage-modal-title");

  const dialog = document.createElement("div");
  dialog.className = "garage-modal-dialog";

  const header = document.createElement("div");
  header.className = "garage-modal-header";

  const titleWrap = document.createElement("div");
  const title = document.createElement("h2");
  title.id = "garage-modal-title";
  title.className = "panel-title";
  title.textContent = "My Garage (Optional)";
  const sub = document.createElement("p");
  sub.className = "panel-subtitle";
  sub.textContent =
    "Save multiple vehicles for 1-click quick switching in the top bar.";
  titleWrap.append(title, sub);

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "garage-close-btn";
  closeBtn.setAttribute("aria-label", "Close My Garage modal");
  closeBtn.textContent = "×";
  closeBtn.addEventListener("click", closeGarageModal);

  header.append(titleWrap, closeBtn);

  const form = document.createElement("form");
  form.className = "garage-form";

  const contactGrid = document.createElement("div");
  contactGrid.className = "garage-contact-grid";

  const emailField = document.createElement("label");
  emailField.className = "garage-field";
  const emailLbl = document.createElement("span");
  emailLbl.className = "garage-field-label";
  emailLbl.textContent = "Email";
  const emailRow = document.createElement("div");
  emailRow.className = "garage-email-row";
  const emailInput = document.createElement("input");
  emailInput.type = "email";
  emailInput.className = "garage-input";
  emailInput.placeholder = "commuter@blr.in";
  emailInput.required = true;
  emailInput.value =
    (currentProfile && currentProfile.email) ||
    window.localStorage.getItem(STORAGE_EMAIL_KEY) ||
    "";
  const loadBtn = document.createElement("button");
  loadBtn.type = "button";
  loadBtn.className = "garage-secondary-btn";
  loadBtn.textContent = "Load";
  emailRow.append(emailInput, loadBtn);
  emailField.append(emailLbl, emailRow);

  const phoneField = document.createElement("label");
  phoneField.className = "garage-field";
  const phoneLbl = document.createElement("span");
  phoneLbl.className = "garage-field-label";
  phoneLbl.textContent = "Phone";
  const phoneInput = document.createElement("input");
  phoneInput.type = "tel";
  phoneInput.className = "garage-input";
  phoneInput.placeholder = "+91 9876543210";
  phoneInput.required = true;
  phoneInput.value = (currentProfile && currentProfile.phone) || "";
  phoneField.append(phoneLbl, phoneInput);

  contactGrid.append(emailField, phoneField);

  const vehiclesHeader = document.createElement("div");
  vehiclesHeader.className = "garage-vehicles-header";
  const vehiclesTitle = document.createElement("span");
  vehiclesTitle.className = "garage-field-label";
  vehiclesTitle.textContent = "Saved Vehicles";
  const addVehicleBtn = document.createElement("button");
  addVehicleBtn.type = "button";
  addVehicleBtn.className = "garage-secondary-btn";
  addVehicleBtn.textContent = "+ Add Vehicle";
  vehiclesHeader.append(vehiclesTitle, addVehicleBtn);

  const vehiclesList = document.createElement("div");
  vehiclesList.className = "garage-vehicles-list";
  renderVehicleRows(vehiclesList);

  const statusMsg = document.createElement("div");
  statusMsg.className = "garage-status-msg";
  statusMsg.setAttribute("role", "status");

  const footer = document.createElement("div");
  footer.className = "garage-modal-footer";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "garage-secondary-btn";
  cancelBtn.textContent = "Cancel";
  cancelBtn.addEventListener("click", closeGarageModal);

  const saveBtn = document.createElement("button");
  saveBtn.type = "submit";
  saveBtn.className = "garage-primary-btn";
  saveBtn.textContent = "Save Garage";

  footer.append(cancelBtn, saveBtn);

  addVehicleBtn.addEventListener("click", () => {
    modalDraftVehicles.push({
      label: "Compact Car (4W)",
      vehicle_type: "compact_car",
    });
    renderVehicleRows(vehiclesList);
  });

  loadBtn.addEventListener("click", async () => {
    const email = emailInput.value.trim();
    if (!email) {
      statusMsg.textContent = "Enter an email to load a saved garage.";
      return;
    }
    statusMsg.textContent = "Loading profile...";
    try {
      const profile = await fetchUserProfile(email);
      currentProfile = profile;
      emailInput.value = profile.email;
      phoneInput.value = profile.phone;
      modalDraftVehicles =
        profile.vehicles && profile.vehicles.length > 0
          ? profile.vehicles.map((v) => ({
              label: v.label,
              vehicle_type: v.vehicle_type,
            }))
          : [{ label: "Compact Car (4W)", vehicle_type: "compact_car" }];
      renderVehicleRows(vehiclesList);
      renderQuickSwitch(profile);
      window.localStorage.setItem(STORAGE_EMAIL_KEY, profile.email);
      statusMsg.textContent = `Loaded ${profile.vehicles.length} vehicle(s).`;
    } catch (err) {
      statusMsg.textContent = err.message || "Profile not found.";
    }
  });

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    statusMsg.textContent = "Saving garage...";
    saveBtn.disabled = true;
    try {
      const cleanedVehicles = modalDraftVehicles
        .map((v) => ({
          label: String(v.label || "").trim(),
          vehicle_type: v.vehicle_type,
        }))
        .filter((v) => v.label.length > 0);

      const saved = await saveUserProfile({
        email: emailInput.value.trim(),
        phone: phoneInput.value.trim(),
        vehicles: cleanedVehicles,
      });

      currentProfile = saved;
      window.localStorage.setItem(STORAGE_EMAIL_KEY, saved.email);
      renderQuickSwitch(saved);

      if (
        saved.vehicles.length > 0 &&
        window.ParkPulseApp &&
        typeof window.ParkPulseApp.setVehicleType === "function"
      ) {
        await window.ParkPulseApp.setVehicleType(saved.vehicles[0].vehicle_type);
      }

      statusMsg.textContent = `Saved ${saved.vehicles.length} vehicle(s) to SQLite.`;
      window.setTimeout(closeGarageModal, 450);
    } catch (err) {
      statusMsg.textContent = err.message || "Failed to save garage.";
    } finally {
      saveBtn.disabled = false;
    }
  });

  backdrop.addEventListener("click", (ev) => {
    if (ev.target === backdrop) {
      closeGarageModal();
    }
  });

  form.append(contactGrid, vehiclesHeader, vehiclesList, statusMsg, footer);
  dialog.append(header, form);
  backdrop.appendChild(dialog);
  modalSlot.replaceChildren(backdrop);
}

async function restoreSavedGarageOnBoot() {
  const savedEmail = window.localStorage.getItem(STORAGE_EMAIL_KEY);
  if (!savedEmail) {
    return;
  }
  try {
    const profile = await fetchUserProfile(savedEmail);
    currentProfile = profile;
    renderQuickSwitch(profile);
  } catch {
    // Ignore if DB was reset or email no longer exists.
  }
}

function initGarageAndTelemetry() {
  document.addEventListener("parkpulse:open-garage", openGarageModal);
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      closeGarageModal();
    }
  });

  document.addEventListener("parkpulse:slot-update", scheduleTelemetryRefresh);
  const zoneSelect = document.getElementById("zone-select");
  if (zoneSelect) {
    zoneSelect.addEventListener("change", () => {
      window.setTimeout(refreshTelemetry, 50);
    });
  }

  restoreSavedGarageOnBoot();
  refreshTelemetry();
}

document.addEventListener("DOMContentLoaded", initGarageAndTelemetry);

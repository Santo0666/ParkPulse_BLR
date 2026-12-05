/**
 * ParkPulse BLR — Collapsible Judge Demo Control Bar
 * Zero innerHTML usage; uses textContent and safe DOM construction only.
 */

import { fetchSlots } from "./api.js";
import { triggerFifteenMinWarning } from "./compliance.js";

function getApp() {
  return window.ParkPulseApp || null;
}

function getState() {
  const app = getApp();
  if (app && typeof app.getState === "function") {
    return app.getState();
  }
  return {
    zoneId: "indiranagar-12th-main",
    side: "left",
    simDate: null,
    simTime: null,
    slotsById: new Map(),
  };
}

function getCurrentIstHour() {
  const nowUtcMs = Date.now();
  const istMs = nowUtcMs + 5.5 * 60 * 60 * 1000;
  return new Date(istMs).getUTCHours();
}

function resolveDateButtonTime(currentSimTime) {
  if (currentSimTime) {
    return currentSimTime;
  }
  const istHour = getCurrentIstHour();
  // During daytime legal hours use live clock; outside daytime use 14:00 IST so parity rules show clearly.
  if (istHour >= 8 && istHour < 17) {
    return null;
  }
  return "14:00";
}

function updateClockPillAndButtons() {
  const state = getState();
  const clockPill = document.getElementById("demo-clock-pill");
  const oddBtn = document.getElementById("demo-btn-odd");
  const evenBtn = document.getElementById("demo-btn-even");
  const cautionBtn = document.getElementById("demo-btn-caution");
  const noParkBtn = document.getElementById("demo-btn-noparking");
  const resetBtn = document.getElementById("demo-btn-reset");

  if (clockPill) {
    if (!state.simDate && !state.simTime) {
      clockPill.textContent = "Clock: Live IST";
    } else {
      const d = state.simDate || "Today IST";
      const t = state.simTime ? `${state.simTime} IST` : "Live Time";
      clockPill.textContent = `Sim: ${d} · ${t}`;
    }
  }

  if (oddBtn) {
    oddBtn.classList.toggle("is-active", state.simDate === "2026-12-05");
  }
  if (evenBtn) {
    evenBtn.classList.toggle("is-active", state.simDate === "2026-12-06");
  }
  if (cautionBtn) {
    cautionBtn.classList.toggle("is-active", state.simTime === "17:50");
  }
  if (noParkBtn) {
    noParkBtn.classList.toggle("is-active", state.simTime === "18:05");
  }
  if (resetBtn) {
    resetBtn.classList.toggle("is-active", !state.simDate && !state.simTime);
  }
}

function setFeedback(message) {
  const el = document.getElementById("demo-status-feedback");
  if (el) {
    el.textContent = message;
  }
}

async function flipSlotInd12S1() {
  const flipBtn = document.getElementById("demo-btn-flip-s1");
  if (flipBtn) {
    flipBtn.disabled = true;
  }

  try {
    const state = getState();
    let currentSlot =
      state.slotsById instanceof Map
        ? state.slotsById.get("IND12-S1")
        : null;

    if (!currentSlot) {
      const zoneSlots = await fetchSlots("indiranagar-12th-main");
      currentSlot = zoneSlots.find((s) => s.slot_id === "IND12-S1") || null;
    }

    const prevStatus = currentSlot ? currentSlot.status : "free";
    const nextStatus = prevStatus === "occupied" ? "free" : "occupied";

    const response = await fetch("/api/slots/update", {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        zone_id: "indiranagar-12th-main",
        slots: [
          {
            slot_id: "IND12-S1",
            status: nextStatus,
            confidence: 0.96,
            vehicle_type: nextStatus === "occupied" ? "car" : null,
          },
        ],
      }),
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const result = await response.json();
    const app = getApp();
    if (app && typeof app.refreshSearch === "function") {
      await app.refreshSearch();
    }

    setFeedback(
      `IND12-S1 flipped ${prevStatus.toUpperCase()} -> ${nextStatus.toUpperCase()} (${result.flips_logged} flip logged, WebSocket + radius re-search triggered).`
    );
  } catch (err) {
    setFeedback(`Failed to flip IND12-S1: ${err.message}`);
  } finally {
    if (flipBtn) {
      flipBtn.disabled = false;
    }
  }
}

function buildDemoControlBar() {
  const slot = document.getElementById("demo-controls-slot");
  if (!slot) {
    return;
  }

  const card = document.createElement("article");
  card.id = "demo-controls-card";
  card.className = "demo-controls-card";

  const header = document.createElement("header");
  header.className = "demo-controls-header";

  const titleGroup = document.createElement("div");
  titleGroup.className = "panel-title-group";

  const title = document.createElement("h2");
  title.className = "demo-controls-title";
  title.textContent = "Judge Demo Control Bar";

  const subtitle = document.createElement("p");
  subtitle.className = "demo-controls-subtitle";
  subtitle.textContent =
    "1-click IST date/time simulation, 15-min cutoff alert trigger & live WebSocket slot flip";

  titleGroup.append(title, subtitle);

  const headerActions = document.createElement("div");
  headerActions.className = "demo-header-actions";

  const clockPill = document.createElement("span");
  clockPill.id = "demo-clock-pill";
  clockPill.className = "demo-clock-pill";
  clockPill.textContent = "Clock: Live IST";

  const collapseBtn = document.createElement("button");
  collapseBtn.type = "button";
  collapseBtn.id = "demo-collapse-btn";
  collapseBtn.className = "demo-collapse-btn";
  collapseBtn.setAttribute("aria-expanded", "true");
  collapseBtn.setAttribute("aria-controls", "demo-controls-body");
  collapseBtn.textContent = "Collapse";

  headerActions.append(clockPill, collapseBtn);
  header.append(titleGroup, headerActions);

  const body = document.createElement("div");
  body.id = "demo-controls-body";
  body.className = "demo-controls-body";

  const grid = document.createElement("div");
  grid.className = "demo-controls-grid";

  const oddBtn = document.createElement("button");
  oddBtn.type = "button";
  oddBtn.id = "demo-btn-odd";
  oddBtn.className = "demo-btn";
  oddBtn.textContent = "Odd Date (Dec 5)";

  const evenBtn = document.createElement("button");
  evenBtn.type = "button";
  evenBtn.id = "demo-btn-even";
  evenBtn.className = "demo-btn";
  evenBtn.textContent = "Even Date (Dec 6)";

  const cautionBtn = document.createElement("button");
  cautionBtn.type = "button";
  cautionBtn.id = "demo-btn-caution";
  cautionBtn.className = "demo-btn demo-btn--amber";
  cautionBtn.textContent = "Simulate 5:50 PM (Caution)";

  const noParkBtn = document.createElement("button");
  noParkBtn.type = "button";
  noParkBtn.id = "demo-btn-noparking";
  noParkBtn.className = "demo-btn demo-btn--danger";
  noParkBtn.textContent = "Simulate 6:05 PM (No Parking)";

  const resetBtn = document.createElement("button");
  resetBtn.type = "button";
  resetBtn.id = "demo-btn-reset";
  resetBtn.className = "demo-btn is-active";
  resetBtn.textContent = "Reset to Live IST";

  const alert15Btn = document.createElement("button");
  alert15Btn.type = "button";
  alert15Btn.id = "demo-btn-alert15";
  alert15Btn.className = "demo-btn demo-btn--amber";
  alert15Btn.textContent = "Trigger 15-Min Warning Alert";

  const flipS1Btn = document.createElement("button");
  flipS1Btn.type = "button";
  flipS1Btn.id = "demo-btn-flip-s1";
  flipS1Btn.className = "demo-btn demo-btn--emerald";
  flipS1Btn.textContent = "Flip Slot IND12-S1 Manually";

  grid.append(
    oddBtn,
    evenBtn,
    cautionBtn,
    noParkBtn,
    resetBtn,
    alert15Btn,
    flipS1Btn
  );

  const feedback = document.createElement("div");
  feedback.id = "demo-status-feedback";
  feedback.className = "demo-status-feedback";
  feedback.setAttribute("role", "status");
  feedback.textContent = "Ready — Live IST active.";

  body.append(grid, feedback);
  card.append(header, body);
  slot.replaceChildren(card);

  collapseBtn.addEventListener("click", () => {
    const isCurrentlyExpanded =
      collapseBtn.getAttribute("aria-expanded") === "true";
    const nextExpanded = !isCurrentlyExpanded;
    collapseBtn.setAttribute("aria-expanded", nextExpanded ? "true" : "false");
    collapseBtn.textContent = nextExpanded ? "Collapse" : "Expand";
    body.hidden = !nextExpanded;
  });

  oddBtn.addEventListener("click", async () => {
    const app = getApp();
    if (!app || typeof app.setSimClock !== "function") {
      return;
    }
    const state = getState();
    const simTime = resolveDateButtonTime(state.simTime);
    await app.setSimClock("2026-12-05", simTime);
    updateClockPillAndButtons();
    setFeedback(
      `Simulated Odd Date (2026-12-05${simTime ? ` @ ${simTime} IST` : ""}) — Left side legal on odd-even roads.`
    );
  });

  evenBtn.addEventListener("click", async () => {
    const app = getApp();
    if (!app || typeof app.setSimClock !== "function") {
      return;
    }
    const state = getState();
    const simTime = resolveDateButtonTime(state.simTime);
    await app.setSimClock("2026-12-06", simTime);
    updateClockPillAndButtons();
    setFeedback(
      `Simulated Even Date (2026-12-06${simTime ? ` @ ${simTime} IST` : ""}) — Right side legal on odd-even roads.`
    );
  });

  cautionBtn.addEventListener("click", async () => {
    const app = getApp();
    if (!app || typeof app.setSimClock !== "function") {
      return;
    }
    const state = getState();
    await app.setSimClock(state.simDate, "17:50");
    updateClockPillAndButtons();
    setFeedback(
      "Simulated 5:50 PM IST (17:50) — Caution window evaluated before 18:00 cutoff."
    );
  });

  noParkBtn.addEventListener("click", async () => {
    const app = getApp();
    if (!app || typeof app.setSimClock !== "function") {
      return;
    }
    const state = getState();
    await app.setSimClock(state.simDate, "18:05");
    updateClockPillAndButtons();
    setFeedback(
      "Simulated 6:05 PM IST (18:05) — Post-cutoff / peak-hour No Parking enforced."
    );
  });

  resetBtn.addEventListener("click", async () => {
    const app = getApp();
    if (!app || typeof app.setSimClock !== "function") {
      return;
    }
    await app.setSimClock(null, null);
    updateClockPillAndButtons();
    setFeedback("Reset to Live IST clock.");
  });

  alert15Btn.addEventListener("click", async () => {
    alert15Btn.disabled = true;
    try {
      const session = await triggerFifteenMinWarning();
      setFeedback(
        `15-Min Warning Alert fired for ${session.slot_id} (${session.side.toUpperCase()}).`
      );
    } catch (err) {
      setFeedback(`Alert trigger failed: ${err.message}`);
    } finally {
      alert15Btn.disabled = false;
    }
  });

  flipS1Btn.addEventListener("click", () => {
    flipSlotInd12S1();
  });

  document.addEventListener("parkpulse:sim-clock-change", updateClockPillAndButtons);
  updateClockPillAndButtons();
}

document.addEventListener("DOMContentLoaded", buildDemoControlBar);

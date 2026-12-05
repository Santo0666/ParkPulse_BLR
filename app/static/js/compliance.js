/**
 * ParkPulse BLR — BTP Curbside Compliance Checker, Active Timer & Shopkeeper Privacy Trust
 * Security: Zero innerHTML usage anywhere; all dynamic strings assigned via textContent.
 */

import { checkCompliance, fetchSlots, fetchVisionStatus } from "./api.js";

const VERDICT_LABELS = {
  safe: "LEGAL TO PARK",
  caution: "CAUTION — CUTOFF SOON",
  no_parking: "NO PARKING / TOW RISK",
};

const VERDICT_ICONS = {
  safe: "[OK]",
  caution: "[!]",
  no_parking: "[X]",
};

const SESSION_ANCHOR_KEY = "parkpulse_active_session_anchor";

let stateGetter = null;
let lastVerdict = null;
let activeTimerState = null;
let countdownIntervalId = null;
let bannerDismissedForKey = null;
let popupListenerBound = false;
let visionListenerBound = false;

function getAppState() {
  if (typeof stateGetter === "function") {
    return stateGetter();
  }
  if (window.ParkPulseApp && typeof window.ParkPulseApp.getState === "function") {
    return window.ParkPulseApp.getState();
  }
  return {
    zoneId: "indiranagar-12th-main",
    vehicleType: "compact_car",
    side: "left",
    simDate: null,
    simTime: null,
    zones: [],
    slotsById: new Map(),
  };
}

async function jsonRequest(url, options = {}) {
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
      // Preserve HTTP status fallback if error body is non-JSON.
    }
    throw new Error(detail);
  }

  return response.json();
}

function formatIstClock(isoString) {
  if (!isoString || typeof isoString !== "string") {
    return "--";
  }
  const timePart = isoString.split("T")[1];
  if (!timePart) {
    return isoString;
  }
  return `${timePart.slice(0, 5)} IST`;
}

function formatCountdownHms(totalSeconds) {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(safe / 3600);
  const mins = Math.floor((safe % 3600) / 60);
  const secs = safe % 60;
  return [hours, mins, secs]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
}

function resolveZoneName(zoneId) {
  const state = getAppState();
  const found =
    Array.isArray(state.zones) &&
    state.zones.find((z) => z.zone_id === zoneId);
  return found ? found.name : zoneId;
}

function updateSideButtons(activeSide) {
  const buttons = document.querySelectorAll("#side-toggle .side-btn");
  buttons.forEach((btn) => {
    const isActive = btn.dataset.side === activeSide;
    btn.classList.toggle("is-active", isActive);
    btn.setAttribute("aria-pressed", isActive ? "true" : "false");
  });
}

function renderComplianceVerdict(verdict, zoneName) {
  const box = document.getElementById("btp-verdict-box");
  const badge = document.getElementById("btp-verdict-badge");
  const summary = document.getElementById("btp-rule-summary");
  const cutoff = document.getElementById("btp-cutoff-time");
  const minsRemaining = document.getElementById("btp-mins-remaining");
  const evaluatedAt = document.getElementById("btp-evaluated-at");
  const parityPill = document.getElementById("btp-parity-pill");
  const zoneBadge = document.getElementById("btp-zone-name");

  if (zoneBadge && zoneName) {
    zoneBadge.textContent = zoneName;
  }

  const level = verdict.warning_level || "no_parking";
  if (box) {
    box.classList.remove("verdict-safe", "verdict-caution", "verdict-no_parking");
    box.classList.add(`verdict-${level}`);
  }

  if (badge) {
    const icon = VERDICT_ICONS[level] || "[!]";
    const label = VERDICT_LABELS[level] || "CHECK STATUS";
    badge.textContent = `${icon} ${label}`;
  }

  if (summary) {
    summary.textContent = verdict.rule_summary || "Rule details unavailable.";
  }

  if (cutoff) {
    cutoff.textContent = verdict.next_cutoff_time
      ? `${verdict.next_cutoff_time} IST`
      : "--";
  }

  if (minsRemaining) {
    const mins = Number(verdict.minutes_remaining ?? 0);
    minsRemaining.textContent = verdict.is_legal_now ? `${mins} min` : "0 min";
  }

  if (evaluatedAt) {
    evaluatedAt.textContent = formatIstClock(verdict.evaluated_at);
  }

  if (parityPill) {
    const parity = verdict.active_date_parity
      ? verdict.active_date_parity.toUpperCase()
      : "--";
    parityPill.textContent = `Date Parity: ${parity}`;
  }
}

/**
 * Refresh the BTP Compliance Checker panel from GET /api/compliance/check.
 */
export async function refreshCompliance(state) {
  if (!state || !state.zoneId) {
    return null;
  }

  updateSideButtons(state.side);
  const zoneLabel = resolveZoneName(state.zoneId);

  try {
    const verdict = await checkCompliance({
      zoneId: state.zoneId,
      side: state.side,
      simDate: state.simDate,
      simTime: state.simTime,
    });
    lastVerdict = verdict;
    renderComplianceVerdict(verdict, zoneLabel);
    return verdict;
  } catch (err) {
    const summary = document.getElementById("btp-rule-summary");
    const badge = document.getElementById("btp-verdict-badge");
    if (badge) {
      badge.textContent = "[!] CHECK UNAVAILABLE";
    }
    if (summary) {
      summary.textContent = `Unable to fetch BTP compliance: ${err.message}`;
    }
    return null;
  }
}

/* =====================================================================
 * SHOPKEEPER PRIVACY TRUST CARD (GET /api/vision/status)
 * ===================================================================== */

function renderPrivacyTrustCard(status) {
  if (!status) {
    return;
  }
  const interval = Number(status.sample_interval_sec ?? 15);
  const intervalLabel = Number.isInteger(interval)
    ? `${interval}s`
    : `${interval.toFixed(1)}s`;
  const diskBytes = Number(status.disk_storage_bytes ?? 0);
  const dvrDisabled = status.dvr_archive_access === false;

  const samplingEl = document.getElementById("privacy-val-sampling");
  const diskEl = document.getElementById("privacy-val-disk");
  const dvrEl = document.getElementById("privacy-val-dvr");
  const payloadEl = document.getElementById("privacy-val-payload");
  const badgeEl = document.getElementById("privacy-trust-badge");

  if (samplingEl) {
    samplingEl.textContent = `1 frame / ${intervalLabel}`;
  }
  if (diskEl) {
    diskEl.textContent = `${diskBytes} bytes`;
  }
  if (dvrEl) {
    dvrEl.textContent = dvrDisabled ? "Disabled" : "Enabled";
  }
  if (payloadEl) {
    payloadEl.textContent = "~200B JSON";
  }
  if (badgeEl) {
    badgeEl.textContent =
      diskBytes === 0 && dvrDisabled ? "DPDP VERIFIED" : "CHECK PRIVACY";
  }
}

export async function refreshPrivacyTrustCard() {
  try {
    const status = await fetchVisionStatus();
    renderPrivacyTrustCard(status);
    return status;
  } catch {
    return null;
  }
}

/* =====================================================================
 * IN-APP WARNING BANNER & BROWSER NOTIFICATION (WITH TOAST FALLBACK)
 * ===================================================================== */

function showToastFallback(title, body, severity = "info") {
  const slot = document.getElementById("compliance-toast-slot");
  if (!slot) {
    return;
  }

  const toast = document.createElement("div");
  toast.className = `compliance-toast compliance-toast--${severity}`;
  toast.setAttribute("role", "status");

  const textWrap = document.createElement("div");
  textWrap.className = "compliance-toast-text";

  const titleEl = document.createElement("div");
  titleEl.className = "compliance-toast-title";
  titleEl.textContent = title;

  const bodyEl = document.createElement("div");
  bodyEl.textContent = body;

  textWrap.append(titleEl, bodyEl);

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "compliance-toast-close";
  closeBtn.setAttribute("aria-label", "Dismiss notification");
  closeBtn.textContent = "×";
  closeBtn.addEventListener("click", () => {
    toast.remove();
  });

  toast.append(textWrap, closeBtn);
  slot.appendChild(toast);

  window.setTimeout(() => {
    if (toast.isConnected) {
      toast.remove();
    }
  }, 8000);
}

function dispatchWarningAlert({ title, body, severity, forceToast = false }) {
  let browserNotified = false;
  if (
    typeof window.Notification !== "undefined" &&
    window.Notification.permission === "granted"
  ) {
    try {
      new window.Notification(title, {
        body,
        tag: "parkpulse-btp-compliance",
      });
      browserNotified = true;
    } catch {
      browserNotified = false;
    }
  }

  if (!browserNotified || forceToast) {
    showToastFallback(title, body, severity);
  }
}

function hideAlertBanner() {
  const banner = document.getElementById("compliance-alert-banner");
  if (!banner) {
    return;
  }
  banner.hidden = true;
  banner.replaceChildren();
  banner.classList.remove(
    "compliance-alert-banner--amber",
    "compliance-alert-banner--red"
  );
}

function renderAlertBanner({ severity, title, body, dismissKey }) {
  const banner = document.getElementById("compliance-alert-banner");
  if (!banner || bannerDismissedForKey === dismissKey) {
    return;
  }

  banner.classList.remove(
    "compliance-alert-banner--amber",
    "compliance-alert-banner--red"
  );
  banner.classList.add(`compliance-alert-banner--${severity}`);
  banner.hidden = false;

  const content = document.createElement("div");
  content.className = "compliance-alert-content";

  const titleEl = document.createElement("div");
  titleEl.className = "compliance-alert-title";
  titleEl.textContent = title;

  const bodyEl = document.createElement("div");
  bodyEl.className = "compliance-alert-body";
  bodyEl.textContent = body;

  content.append(titleEl, bodyEl);

  const actions = document.createElement("div");
  actions.className = "compliance-alert-actions";

  if (activeTimerState && activeTimerState.session) {
    const leftBtn = document.createElement("button");
    leftBtn.type = "button";
    leftBtn.className = "compliance-alert-btn compliance-alert-btn--primary";
    leftBtn.textContent = "I Left";
    leftBtn.addEventListener("click", () => {
      endActiveSession();
    });
    actions.appendChild(leftBtn);
  }

  const dismissBtn = document.createElement("button");
  dismissBtn.type = "button";
  dismissBtn.className = "compliance-alert-btn";
  dismissBtn.textContent = "Dismiss";
  dismissBtn.addEventListener("click", () => {
    bannerDismissedForKey = dismissKey;
    hideAlertBanner();
  });

  actions.appendChild(dismissBtn);
  banner.replaceChildren(content, actions);
}

/* =====================================================================
 * ACTIVE COMPLIANCE TIMER (SQLITE-BACKED 1-SECOND COUNTDOWN)
 * ===================================================================== */

function saveSessionAnchor(timerState) {
  if (!timerState || !timerState.session) {
    window.sessionStorage.removeItem(SESSION_ANCHOR_KEY);
    return;
  }
  try {
    window.sessionStorage.setItem(
      SESSION_ANCHOR_KEY,
      JSON.stringify({
        sessionId: timerState.session.id,
        anchorWallMs: timerState.anchorWallMs,
        anchorVirtualMs: timerState.anchorVirtualMs,
        isSimulated: timerState.isSimulated,
        isLegalNow: timerState.isLegalNow,
      })
    );
  } catch {
    // Ignore storage errors if private mode blocks sessionStorage.
  }
}

function loadSessionAnchor(sessionId) {
  try {
    const raw = window.sessionStorage.getItem(SESSION_ANCHOR_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw);
    if (parsed && Number(parsed.sessionId) === Number(sessionId)) {
      return parsed;
    }
  } catch {
    return null;
  }
  return null;
}

function computeRemainingSeconds(timerState) {
  if (!timerState || !timerState.session) {
    return 0;
  }
  if (typeof timerState.forcedRemainingSec === "number") {
    return Math.max(0, Math.floor(timerState.forcedRemainingSec));
  }
  if (!timerState.isLegalNow) {
    return 0;
  }
  const cutoffMs = Date.parse(timerState.session.cutoff_at);
  if (Number.isNaN(cutoffMs)) {
    return 0;
  }
  const virtualNowMs = timerState.isSimulated
    ? timerState.anchorVirtualMs + (Date.now() - timerState.anchorWallMs)
    : Date.now();
  return Math.max(0, Math.floor((cutoffMs - virtualNowMs) / 1000));
}

function renderTimerEmptyState() {
  const emptyEl = document.getElementById("timer-empty-state");
  const activeEl = document.getElementById("timer-active-state");
  const panelEl = document.getElementById("compliance-timer-panel");
  const statusPill = document.getElementById("timer-status-pill");

  if (emptyEl) {
    emptyEl.hidden = false;
  }
  if (activeEl) {
    activeEl.hidden = true;
  }
  if (panelEl) {
    panelEl.classList.remove("is-caution", "is-critical");
  }
  if (statusPill) {
    statusPill.textContent = "NO ACTIVE SESSION";
  }
}

function tickCountdown(forceToast = false) {
  if (!activeTimerState || !activeTimerState.session) {
    renderTimerEmptyState();
    hideAlertBanner();
    return;
  }

  if (
    typeof activeTimerState.forcedRemainingSec === "number" &&
    !forceToast
  ) {
    activeTimerState.forcedRemainingSec = Math.max(
      0,
      activeTimerState.forcedRemainingSec - 1
    );
  }

  const session = activeTimerState.session;
  const remainingSec = computeRemainingSeconds(activeTimerState);
  const minsRemaining = remainingSec > 0 ? Math.ceil(remainingSec / 60) : 0;

  const emptyEl = document.getElementById("timer-empty-state");
  const activeEl = document.getElementById("timer-active-state");
  const panelEl = document.getElementById("compliance-timer-panel");
  const statusPill = document.getElementById("timer-status-pill");
  const slotBadge = document.getElementById("timer-slot-badge");
  const zoneLabel = document.getElementById("timer-zone-label");
  const warnBadge = document.getElementById("timer-warning-badge");
  const clockEl = document.getElementById("timer-countdown-clock");
  const cutoffEl = document.getElementById("timer-cutoff-label");
  const ruleNoteEl = document.getElementById("timer-rule-note");

  if (emptyEl) {
    emptyEl.hidden = true;
  }
  if (activeEl) {
    activeEl.hidden = false;
  }
  if (slotBadge) {
    slotBadge.textContent = `${session.slot_id} · ${String(session.side).toUpperCase()}`;
  }
  if (zoneLabel) {
    zoneLabel.textContent = resolveZoneName(session.zone_id);
  }
  if (clockEl) {
    clockEl.textContent = formatCountdownHms(remainingSec);
  }
  if (cutoffEl) {
    cutoffEl.textContent = formatIstClock(session.cutoff_at);
  }
  if (ruleNoteEl) {
    ruleNoteEl.textContent = session.rule_summary || "";
  }
  if (statusPill) {
    statusPill.textContent = `ACTIVE · #${session.id}`;
  }

  const isCritical =
    !activeTimerState.isLegalNow || remainingSec === 0 || minsRemaining <= 5;
  const isWarning = !isCritical && minsRemaining <= 15;

  if (panelEl) {
    panelEl.classList.toggle("is-caution", isWarning);
    panelEl.classList.toggle("is-critical", isCritical);
  }

  if (warnBadge) {
    warnBadge.classList.remove(
      "timer-warning-badge--safe",
      "timer-warning-badge--caution",
      "timer-warning-badge--critical"
    );
    if (isCritical) {
      warnBadge.classList.add("timer-warning-badge--critical");
      warnBadge.textContent =
        !activeTimerState.isLegalNow || remainingSec === 0
          ? "[X] NO PARKING / TOW RISK"
          : "[!] CRITICAL <= 5 MIN";
    } else if (isWarning) {
      warnBadge.classList.add("timer-warning-badge--caution");
      warnBadge.textContent = `[!] 15-MIN WARNING (${minsRemaining}m)`;
    } else {
      warnBadge.classList.add("timer-warning-badge--safe");
      warnBadge.textContent = "[OK] LEGAL WINDOW";
    }
  }

  if (minsRemaining <= 15) {
    const severity = isCritical ? "red" : "amber";
    const alertTitle = isCritical
      ? `BTP CRITICAL ALERT · ${session.slot_id} (${String(session.side).toUpperCase()})`
      : `BTP 15-MIN WARNING · ${session.slot_id} (${String(session.side).toUpperCase()})`;
    const alertBody =
      !activeTimerState.isLegalNow || remainingSec === 0
        ? `No-Parking / Tow Risk active at ${resolveZoneName(session.zone_id)}. Move vehicle immediately!`
        : `Only ${minsRemaining} min (${formatCountdownHms(remainingSec)}) left before ${formatIstClock(session.cutoff_at)} BTP cutoff.`;

    renderAlertBanner({
      severity,
      title: alertTitle,
      body: alertBody,
      dismissKey: `${session.id}:${severity}`,
    });

    const shouldFireNotification =
      forceToast ||
      (severity === "amber" && activeTimerState.alertFiredLevel === null) ||
      (severity === "red" && activeTimerState.alertFiredLevel !== "red");

    if (shouldFireNotification) {
      activeTimerState.alertFiredLevel = severity;
      dispatchWarningAlert({
        title: alertTitle,
        body: alertBody,
        severity,
        forceToast,
      });
    }
  } else {
    hideAlertBanner();
  }
}

function startCountdownInterval() {
  if (countdownIntervalId !== null) {
    window.clearInterval(countdownIntervalId);
  }
  tickCountdown(false);
  countdownIntervalId = window.setInterval(() => {
    tickCountdown(false);
  }, 1000);
}

function stopCountdownInterval() {
  if (countdownIntervalId !== null) {
    window.clearInterval(countdownIntervalId);
    countdownIntervalId = null;
  }
}

function requestNotificationPermissionSafely() {
  if (
    typeof window.Notification !== "undefined" &&
    window.Notification.permission === "default" &&
    typeof window.Notification.requestPermission === "function"
  ) {
    try {
      const maybePromise = window.Notification.requestPermission();
      if (maybePromise && typeof maybePromise.catch === "function") {
        maybePromise.catch(() => {});
      }
    } catch {
      // Ignore browsers that block Notification permission prompts.
    }
  }
}

async function resolveSlotForSide(zoneId, side) {
  const state = getAppState();
  let zoneSlots = [];
  if (state.slotsById instanceof Map && state.slotsById.size > 0) {
    zoneSlots = Array.from(state.slotsById.values()).filter(
      (s) => s.zone_id === zoneId
    );
  }
  if (zoneSlots.length === 0) {
    try {
      zoneSlots = await fetchSlots(zoneId);
    } catch {
      zoneSlots = [];
    }
  }
  const sideSlots = zoneSlots.filter((s) => s.side === side);
  const freeOnSide = sideSlots.find((s) => s.status === "free");
  return freeOnSide || sideSlots[0] || zoneSlots[0] || null;
}

/**
 * Start a SQLite-backed compliance parking timer via POST /api/compliance/park.
 */
export async function startComplianceTimer({
  zoneId,
  slotId,
  side,
  simDateOverride = undefined,
  simTimeOverride = undefined,
  forceToast = false,
} = {}) {
  requestNotificationPermissionSafely();

  const state = getAppState();
  const targetZone = zoneId || state.zoneId;
  const targetSide = side || state.side || "left";
  let targetSlotId = slotId;

  if (!targetSlotId) {
    const resolved = await resolveSlotForSide(targetZone, targetSide);
    if (!resolved) {
      throw new Error(`No curbside slots available in ${targetZone}`);
    }
    targetSlotId = resolved.slot_id;
  }

  const simDate =
    simDateOverride !== undefined ? simDateOverride : state.simDate || null;
  const simTime =
    simTimeOverride !== undefined ? simTimeOverride : state.simTime || null;

  if (activeTimerState && activeTimerState.session) {
    try {
      await jsonRequest(
        `/api/compliance/sessions/${activeTimerState.session.id}`,
        { method: "DELETE" }
      );
    } catch {
      // Continue creating new session if prior session was already closed.
    }
  }

  const session = await jsonRequest("/api/compliance/park", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      zone_id: targetZone,
      slot_id: targetSlotId,
      side: targetSide,
      sim_date: simDate,
      sim_time: simTime,
    }),
  });

  const parkedMs = Date.parse(session.parked_at);
  const isSimulated = Boolean(simDate || simTime);
  bannerDismissedForKey = null;

  activeTimerState = {
    session,
    anchorWallMs: Date.now(),
    anchorVirtualMs: Number.isNaN(parkedMs) ? Date.now() : parkedMs,
    isSimulated,
    isLegalNow: session.is_legal_now !== false,
    forcedRemainingSec: null,
    alertFiredLevel: null,
  };
  saveSessionAnchor(activeTimerState);
  startCountdownInterval();

  if (forceToast && (session.minutes_remaining ?? 999) <= 15) {
    tickCountdown(true);
  }

  const btpFeedback = document.getElementById("btp-park-feedback");
  if (btpFeedback) {
    btpFeedback.textContent = `Active SQLite timer #${session.id} started for ${session.slot_id} (${session.side.toUpperCase()}).`;
  }

  return session;
}

/**
 * End the active parking timer ("I Left") via DELETE /api/compliance/sessions/{id}.
 */
export async function endActiveSession() {
  if (!activeTimerState || !activeTimerState.session) {
    return null;
  }

  const sessionId = activeTimerState.session.id;
  const slotId = activeTimerState.session.slot_id;
  const leftBtn = document.getElementById("timer-left-btn");
  if (leftBtn) {
    leftBtn.disabled = true;
  }

  try {
    const res = await jsonRequest(`/api/compliance/sessions/${sessionId}`, {
      method: "DELETE",
    });
    stopCountdownInterval();
    activeTimerState = null;
    bannerDismissedForKey = null;
    window.sessionStorage.removeItem(SESSION_ANCHOR_KEY);
    hideAlertBanner();
    renderTimerEmptyState();

    const btpFeedback = document.getElementById("btp-park-feedback");
    if (btpFeedback) {
      btpFeedback.textContent = `Ended timer #${sessionId} for ${slotId}.`;
    }

    showToastFallback(
      "Parking Timer Ended",
      `Session #${sessionId} (${slotId}) closed cleanly.`,
      "info"
    );
    return res;
  } finally {
    if (leftBtn) {
      leftBtn.disabled = false;
    }
  }
}

/**
 * Trigger a 15-minute BTP cutoff warning alert immediately for live stage demos.
 */
export async function triggerFifteenMinWarning() {
  if (activeTimerState && activeTimerState.session) {
    bannerDismissedForKey = null;
    activeTimerState.isLegalNow = true;
    activeTimerState.forcedRemainingSec = 14 * 60 + 59;
    activeTimerState.alertFiredLevel = null;
    startCountdownInterval();
    tickCountdown(true);
    return activeTimerState.session;
  }

  const state = getAppState();
  const zoneId = state.zoneId || "indiranagar-12th-main";
  const demoDate = state.simDate || "2026-12-05";
  const dayNum = Number(demoDate.split("-")[2] || "5");
  const isOdd = dayNum % 2 === 1;

  let demoTime = "17:45";
  let demoSide = state.side || "left";
  if (zoneId === "indiranagar-100ft") {
    demoTime = "16:45";
  } else if (zoneId === "koramangala-80ft") {
    demoTime = "18:45";
    demoSide = isOdd ? "left" : "right";
  } else {
    demoTime = "17:45";
    demoSide = isOdd ? "left" : "right";
  }

  if (window.ParkPulseApp && typeof window.ParkPulseApp.setSide === "function") {
    await window.ParkPulseApp.setSide(demoSide);
  } else {
    state.side = demoSide;
  }

  const session = await startComplianceTimer({
    zoneId,
    side: demoSide,
    simDateOverride: demoDate,
    simTimeOverride: demoTime,
    forceToast: true,
  });

  if (activeTimerState) {
    activeTimerState.forcedRemainingSec = 14 * 60 + 59;
    activeTimerState.alertFiredLevel = null;
    tickCountdown(true);
  }

  return session;
}

async function restoreActiveSessionFromDb() {
  try {
    const sessions = await jsonRequest("/api/compliance/sessions");
    if (!Array.isArray(sessions) || sessions.length === 0) {
      renderTimerEmptyState();
      return;
    }
    const latest = sessions[0];
    const savedAnchor = loadSessionAnchor(latest.id);
    const state = getAppState();

    let isLegalNow = true;
    try {
      const verdict = await checkCompliance({
        zoneId: latest.zone_id,
        side: latest.side,
        simDate: state.simDate || latest.parked_at.slice(0, 10),
        simTime: state.simTime || latest.parked_at.slice(11, 16),
      });
      isLegalNow = verdict.is_legal_now;
    } catch {
      isLegalNow = savedAnchor ? Boolean(savedAnchor.isLegalNow) : true;
    }

    const parkedMs = Date.parse(latest.parked_at);
    activeTimerState = {
      session: latest,
      anchorWallMs: savedAnchor ? savedAnchor.anchorWallMs : Date.now(),
      anchorVirtualMs: savedAnchor
        ? savedAnchor.anchorVirtualMs
        : Number.isNaN(parkedMs)
          ? Date.now()
          : parkedMs,
      isSimulated: savedAnchor ? Boolean(savedAnchor.isSimulated) : false,
      isLegalNow,
      forcedRemainingSec: null,
      alertFiredLevel: null,
    };
    startCountdownInterval();
  } catch {
    renderTimerEmptyState();
  }
}

/* =====================================================================
 * UI WIRING: BTP CARD BUTTON + LEAFLET POPUP BUTTON + TIMER CONTROLS
 * ===================================================================== */

function attachPopupParkButton(actionsContainer, slot) {
  if (!actionsContainer || !slot) {
    return;
  }
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "pp-popup-park-btn";
  btn.textContent = "I Parked Here — Start Compliance Timer";

  const feedback = document.createElement("div");
  feedback.className = "pp-popup-park-feedback";

  btn.addEventListener("click", async () => {
    btn.disabled = true;
    feedback.textContent = "Starting timer...";
    try {
      const state = getAppState();
      if (
        slot.zone_id === state.zoneId &&
        slot.side &&
        slot.side !== state.side &&
        window.ParkPulseApp &&
        typeof window.ParkPulseApp.setSide === "function"
      ) {
        await window.ParkPulseApp.setSide(slot.side);
      }
      const session = await startComplianceTimer({
        zoneId: slot.zone_id,
        slotId: slot.slot_id,
        side: slot.side,
      });
      feedback.textContent = `Timer #${session.id} running for ${slot.slot_id}!`;
    } catch (err) {
      feedback.textContent = err.message || "Failed to start timer.";
    } finally {
      btn.disabled = false;
    }
  });

  actionsContainer.replaceChildren(btn, feedback);
}

function ensurePopupListener() {
  if (popupListenerBound) {
    return;
  }
  popupListenerBound = true;
  document.addEventListener("parkpulse:popup-created", (ev) => {
    if (!ev || !ev.detail) {
      return;
    }
    attachPopupParkButton(ev.detail.element, ev.detail.slot);
  });
}

function ensureVisionStatusListener() {
  if (visionListenerBound) {
    return;
  }
  visionListenerBound = true;
  document.addEventListener("parkpulse:vision-status", (ev) => {
    if (ev && ev.detail) {
      renderPrivacyTrustCard(ev.detail);
    }
  });
}

function renderBtpParkButtonSlot() {
  const slot = document.getElementById("btp-park-btn-slot");
  if (!slot) {
    return;
  }

  const btn = document.createElement("button");
  btn.type = "button";
  btn.id = "btp-park-btn";
  btn.className = "btp-park-btn";
  btn.textContent = "I Parked Here — Start Compliance Timer";

  const feedback = document.createElement("div");
  feedback.id = "btp-park-feedback";
  feedback.className = "btp-park-feedback";
  feedback.setAttribute("role", "status");

  btn.addEventListener("click", async () => {
    btn.disabled = true;
    feedback.textContent = "Starting SQLite compliance timer...";
    try {
      const state = getAppState();
      await startComplianceTimer({
        zoneId: state.zoneId,
        side: state.side,
      });
    } catch (err) {
      feedback.textContent = err.message || "Could not start compliance timer.";
    } finally {
      btn.disabled = false;
    }
  });

  slot.replaceChildren(btn, feedback);
}

function bindTimerControls() {
  const leftBtn = document.getElementById("timer-left-btn");
  if (leftBtn && !leftBtn.dataset.bound) {
    leftBtn.dataset.bound = "true";
    leftBtn.addEventListener("click", () => {
      endActiveSession();
    });
  }
}

// Register global listeners at module load so early map popups never miss hooks.
ensurePopupListener();
ensureVisionStatusListener();

/**
 * Bind side toggle events, park buttons, timer restoration, and privacy trust card.
 */
export async function initCompliance(getState, onSideChange) {
  stateGetter = getState;
  ensurePopupListener();
  ensureVisionStatusListener();
  renderBtpParkButtonSlot();
  bindTimerControls();

  const buttons = document.querySelectorAll("#side-toggle .side-btn");
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const side = btn.dataset.side;
      if (side !== "left" && side !== "right") {
        return;
      }
      if (typeof onSideChange === "function") {
        onSideChange(side);
      } else {
        const state = getState();
        state.side = side;
        refreshCompliance(state);
      }
    });
  });

  await Promise.all([
    refreshCompliance(getState()),
    refreshPrivacyTrustCard(),
    restoreActiveSessionFromDb(),
  ]);

  return lastVerdict;
}

window.ParkPulseCompliance = {
  startComplianceTimer,
  endActiveSession,
  triggerFifteenMinWarning,
  refreshPrivacyTrustCard,
  getActiveSession: () => (activeTimerState ? activeTimerState.session : null),
};

/**
 * ParkPulse BLR — BTP Curbside Compliance Checker
 * Fetches /api/compliance/check on zone/side/simulation change and updates DOM safely with textContent.
 */

import { checkCompliance } from "./api.js";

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

  const activeZone =
    Array.isArray(state.zones) &&
    state.zones.find((z) => z.zone_id === state.zoneId);
  const zoneLabel = activeZone ? activeZone.name : state.zoneId;

  try {
    const verdict = await checkCompliance({
      zoneId: state.zoneId,
      side: state.side,
      simDate: state.simDate,
      simTime: state.simTime,
    });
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

/**
 * Bind side toggle events and trigger initial compliance check.
 */
export function initCompliance(getState, onSideChange) {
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

  return refreshCompliance(getState());
}

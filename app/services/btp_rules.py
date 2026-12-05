"""Bengaluru Traffic Police (BTP) odd/even and peak-hour compliance engine."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

from app.db import load_zones_data

IST = timezone(timedelta(hours=5, minutes=30))


def _parse_hhmm(value: str) -> time:
    """Parse an HH:MM 24-hour string into a datetime.time object."""
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid HH:MM time: {value!r}")
    hour, minute = int(parts[0]), int(parts[1])
    return time(hour=hour, minute=minute)


def _resolve_ist_datetime(
    sim_date: Optional[str] = None,
    sim_time: Optional[str] = None,
) -> datetime:
    """Resolve current or simulated IST datetime without ZoneInfo."""
    now_ist = datetime.now(IST)
    target_date = date.fromisoformat(sim_date) if sim_date else now_ist.date()
    target_time = (
        _parse_hhmm(sim_time)
        if sim_time
        else now_ist.time().replace(second=0, microsecond=0)
    )
    return datetime.combine(target_date, target_time, tzinfo=IST)


def _find_zone(zone_id: str) -> dict[str, Any]:
    """Look up a zone configuration from data/blr_zones.json."""
    for zone in load_zones_data().get("zones", []):
        if zone["zone_id"] == zone_id:
            return zone
    raise LookupError(f"Zone '{zone_id}' not found")


def check_btp_compliance(
    zone_id: str,
    side: str,
    sim_date: Optional[str] = None,
    sim_time: Optional[str] = None,
) -> dict[str, Any]:
    """Evaluate BTP parking legality for a zone and road side at current/simulated IST."""
    if side not in ("left", "right"):
        raise ValueError(f"Invalid road side: {side!r}. Must be 'left' or 'right'.")

    zone = _find_zone(zone_id)
    btp_rule = zone["btp_rule"]
    rule_type = btp_rule["rule_type"]

    current_dt = _resolve_ist_datetime(sim_date=sim_date, sim_time=sim_time)
    target_date = current_dt.date()
    active_date_parity = "odd" if target_date.day % 2 == 1 else "even"

    legal_start_str = btp_rule["legal_start"]
    legal_end_str = btp_rule["legal_end"]
    legal_start_dt = datetime.combine(target_date, _parse_hhmm(legal_start_str), tzinfo=IST)
    legal_end_dt = datetime.combine(target_date, _parse_hhmm(legal_end_str), tzinfo=IST)

    if rule_type == "odd_even_and_cutoff":
        odd_side = btp_rule.get("odd_day_side", "left")
        even_side = btp_rule.get("even_day_side", "right")
        legal_side = odd_side if active_date_parity == "odd" else even_side
        side_matches = side == legal_side
        in_window = legal_start_dt <= current_dt < legal_end_dt
        is_legal_now = side_matches and in_window
        next_cutoff_time = legal_end_str
        cutoff_dt = legal_end_dt

        if is_legal_now:
            minutes_remaining = int((cutoff_dt - current_dt).total_seconds() // 60)
            warning_level = "caution" if minutes_remaining <= 30 else "safe"
            rule_summary = (
                f"{active_date_parity.capitalize()} date ({target_date.isoformat()}): "
                f"{side} side legal until {next_cutoff_time} IST ({minutes_remaining} min remaining)."
            )
        else:
            minutes_remaining = 0
            warning_level = "no_parking"
            if not side_matches:
                rule_summary = (
                    f"{active_date_parity.capitalize()} date ({target_date.isoformat()}): "
                    f"only {legal_side} side is legal; {side} side is NO PARKING."
                )
            elif current_dt < legal_start_dt:
                rule_summary = (
                    f"Before legal parking hours ({legal_start_str}-{legal_end_str} IST)."
                )
            else:
                rule_summary = (
                    f"Past {legal_end_str} IST cutoff — High Tow Risk (NO PARKING)."
                )

    elif rule_type == "peak_ban":
        peak_start_str = btp_rule.get("peak_ban_start", legal_end_str)
        peak_end_str = btp_rule.get("peak_ban_end", "21:00")
        peak_start_dt = datetime.combine(target_date, _parse_hhmm(peak_start_str), tzinfo=IST)
        peak_end_dt = datetime.combine(target_date, _parse_hhmm(peak_end_str), tzinfo=IST)

        in_window = legal_start_dt <= current_dt < legal_end_dt
        in_peak_ban = peak_start_dt <= current_dt < peak_end_dt
        is_legal_now = in_window and not in_peak_ban
        next_cutoff_time = peak_start_str
        cutoff_dt = peak_start_dt

        if is_legal_now:
            minutes_remaining = int((cutoff_dt - current_dt).total_seconds() // 60)
            warning_level = "caution" if minutes_remaining <= 30 else "safe"
            rule_summary = (
                f"Both sides legal ({legal_start_str}-{legal_end_str} IST) "
                f"until {peak_start_str} IST peak ban ({minutes_remaining} min remaining)."
            )
        else:
            minutes_remaining = 0
            warning_level = "no_parking"
            if in_peak_ban:
                rule_summary = (
                    f"Peak-hour No-Parking ban active ({peak_start_str}-{peak_end_str} IST)."
                )
            else:
                rule_summary = (
                    f"Outside legal parking hours ({legal_start_str}-{legal_end_str} IST)."
                )
    else:
        raise ValueError(f"Unsupported BTP rule_type: {rule_type!r}")

    return {
        "zone_id": zone_id,
        "side": side,
        "rule_type": rule_type,
        "is_legal_now": is_legal_now,
        "warning_level": warning_level,
        "rule_summary": rule_summary,
        "next_cutoff_time": next_cutoff_time,
        "cutoff_at": cutoff_dt.isoformat(timespec="seconds"),
        "minutes_remaining": minutes_remaining,
        "active_date_parity": active_date_parity,
        "evaluated_at": current_dt.isoformat(timespec="seconds"),
    }

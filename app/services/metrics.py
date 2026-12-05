"""Sustainability & occupancy metrics calculation service."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Optional

from app.db import IST


def compute_metrics(conn: sqlite3.Connection, zone_id: Optional[str] = None) -> dict:
    """Compute live occupancy, daily flips, cruising time saved, and CO2 saved."""
    if zone_id:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_slots,
                COALESCE(SUM(CASE WHEN status = 'free' THEN 1 ELSE 0 END), 0) AS free_slots,
                COALESCE(SUM(CASE WHEN status = 'occupied' THEN 1 ELSE 0 END), 0) AS occupied_slots
            FROM slot_states
            WHERE zone_id = ?
            """,
            (zone_id,),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_slots,
                COALESCE(SUM(CASE WHEN status = 'free' THEN 1 ELSE 0 END), 0) AS free_slots,
                COALESCE(SUM(CASE WHEN status = 'occupied' THEN 1 ELSE 0 END), 0) AS occupied_slots
            FROM slot_states
            """
        ).fetchone()

    total_slots = int(row["total_slots"])
    free_slots = int(row["free_slots"])
    occupied_slots = int(row["occupied_slots"])
    occupancy_pct = round((occupied_slots / total_slots) * 100.0, 1) if total_slots > 0 else 0.0

    today_prefix = datetime.now(IST).strftime("%Y-%m-%d")
    if zone_id:
        flips_row = conn.execute(
            """
            SELECT COUNT(*) AS flips_today
            FROM slot_events
            WHERE zone_id = ? AND occurred_at LIKE ?
            """,
            (zone_id, f"{today_prefix}%"),
        ).fetchone()
    else:
        flips_row = conn.execute(
            """
            SELECT COUNT(*) AS flips_today
            FROM slot_events
            WHERE occurred_at LIKE ?
            """,
            (f"{today_prefix}%",),
        ).fetchone()

    flips_today = int(flips_row["flips_today"])
    cruising_mins_saved = round(free_slots * 4.5 + flips_today * 3.0, 1)
    co2_kg_saved = round(cruising_mins_saved * 0.042, 2)

    return {
        "total_slots": total_slots,
        "free_slots": free_slots,
        "occupied_slots": occupied_slots,
        "occupancy_pct": occupancy_pct,
        "flips_today": flips_today,
        "cruising_mins_saved": cruising_mins_saved,
        "co2_kg_saved": co2_kg_saved,
    }

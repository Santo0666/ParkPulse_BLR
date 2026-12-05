"""SQLite3 (WAL mode) database setup, connection helper, and initial seeding."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "parkpulse.db"
ZONES_JSON_PATH = BASE_DIR / "data" / "blr_zones.json"


def get_db_path() -> Path:
    """Return the active SQLite database path (supports PARKPULSE_DB_PATH override)."""
    env_path = os.getenv("PARKPULSE_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


def load_zones_data() -> dict[str, Any]:
    """Load the static Bengaluru zones and slots configuration from JSON."""
    with ZONES_JSON_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_slot_metadata_map() -> dict[str, dict[str, Any]]:
    """Build a slot_id -> {size_class, partner_shop} lookup from data/blr_zones.json."""
    data = load_zones_data()
    meta: dict[str, dict[str, Any]] = {}
    for zone in data.get("zones", []):
        for slot in zone.get("slots", []):
            default_size = "2W" if slot.get("vehicle_class") == "2W" else "compact_4w"
            meta[slot["slot_id"]] = {
                "size_class": slot.get("size_class", default_size),
                "partner_shop": slot.get("partner_shop"),
            }
    return meta


def enrich_slots_with_metadata(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge size_class and partner_shop from blr_zones.json into slot dicts."""
    meta_map = get_slot_metadata_map()
    enriched: list[dict[str, Any]] = []
    for slot in slots:
        item = dict(slot)
        meta = meta_map.get(item["slot_id"], {})
        default_size = "2W" if item.get("vehicle_class") == "2W" else "compact_4w"
        item["size_class"] = meta.get("size_class", default_size)
        item["partner_shop"] = meta.get("partner_shop")
        enriched.append(item)
    return enriched


def now_ist_iso() -> str:
    """Return the current IST timestamp in ISO-8601 format."""
    return datetime.now(IST).isoformat(timespec="seconds")


def get_db(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a SQLite3 connection configured with WAL mode and foreign keys."""
    target = Path(db_path) if db_path is not None else get_db_path()
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    """Create tables if missing and seed slot_states from data/blr_zones.json if empty."""
    conn = get_db(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS slot_states (
                slot_id       TEXT PRIMARY KEY,
                zone_id       TEXT NOT NULL,
                side          TEXT NOT NULL CHECK (side IN ('left', 'right')),
                lat           REAL NOT NULL,
                lng           REAL NOT NULL,
                vehicle_class TEXT NOT NULL CHECK (vehicle_class IN ('2W', '4W')),
                status        TEXT NOT NULL CHECK (status IN ('free', 'occupied')),
                confidence    REAL NOT NULL DEFAULT 0.95,
                vehicle_type  TEXT NULL,
                updated_at    TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS slot_events (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                slot_id      TEXT NOT NULL,
                zone_id      TEXT NOT NULL,
                old_status   TEXT NOT NULL,
                new_status   TEXT NOT NULL,
                confidence   REAL NOT NULL,
                occurred_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS parking_sessions (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id         TEXT NOT NULL,
                slot_id         TEXT NOT NULL,
                side            TEXT NOT NULL CHECK (side IN ('left', 'right')),
                parked_at       TEXT NOT NULL,
                cutoff_at       TEXT NOT NULL,
                rule_summary    TEXT NOT NULL,
                is_active       INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS user_profiles (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                email       TEXT UNIQUE NOT NULL,
                phone       TEXT NOT NULL,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_vehicles (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id   INTEGER NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                label        TEXT NOT NULL,
                vehicle_type TEXT NOT NULL CHECK (vehicle_type IN ('bike', 'sports_bike', 'compact_car', 'suv'))
            );
            """
        )

        count = conn.execute("SELECT COUNT(*) FROM slot_states").fetchone()[0]
        if count == 0:
            data = load_zones_data()
            ts = now_ist_iso()
            rows = []
            for zone in data.get("zones", []):
                zone_id = zone["zone_id"]
                for slot in zone.get("slots", []):
                    rows.append(
                        (
                            slot["slot_id"],
                            zone_id,
                            slot["side"],
                            float(slot["lat"]),
                            float(slot["lng"]),
                            slot["vehicle_class"],
                            slot.get("initial_status", "free"),
                            0.95,
                            slot.get("initial_vehicle_type"),
                            ts,
                        )
                    )
            conn.executemany(
                """
                INSERT INTO slot_states (
                    slot_id, zone_id, side, lat, lng,
                    vehicle_class, status, confidence, vehicle_type, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
    finally:
        conn.close()

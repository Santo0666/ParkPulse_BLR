"""Core zones, slots, health, and metrics REST endpoints."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

from fastapi import APIRouter, HTTPException, Query

from app.db import enrich_slots_with_metadata, get_db, load_zones_data, now_ist_iso
from app.schemas import (
    AnalyticsResponse,
    HealthResponse,
    MetricsResponse,
    SlotBatchUpdateRequest,
    SlotEventResponse,
    SlotStateResponse,
    SlotUpdateResponse,
    ZoneOccupancyBreakdown,
    ZoneSummary,
)
from app.services.metrics import compute_metrics
from app.services.ws_manager import ws_manager

router = APIRouter(prefix="/api", tags=["zones"])

WsBroadcastHook = Callable[[str, list[dict[str, Any]], dict[str, Any]], Awaitable[None]]


async def _default_ws_broadcast(
    zone_id: str, slots: list[dict[str, Any]], metrics: dict[str, Any]
) -> None:
    """Broadcast live slot updates and metrics to connected /ws/slots clients."""
    await ws_manager.broadcast_json(
        {
            "type": "slot_update",
            "zone_id": zone_id,
            "slots": slots,
            "metrics": metrics,
            "timestamp": now_ist_iso(),
        }
    )


ws_broadcast_hook: WsBroadcastHook = _default_ws_broadcast


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Return service health, loaded zone/slot counts, and privacy mode."""
    zones_data = load_zones_data().get("zones", [])
    conn = get_db()
    try:
        slots_count = conn.execute("SELECT COUNT(*) FROM slot_states").fetchone()[0]
    finally:
        conn.close()

    return HealthResponse(
        status="ok",
        zones_loaded=len(zones_data),
        slots_loaded=int(slots_count),
        privacy_mode="edge_only_zero_disk_storage",
    )


@router.get("/zones", response_model=list[ZoneSummary])
def list_zones() -> list[ZoneSummary]:
    """Return all Bengaluru parking zones with coordinates and BTP rule configs."""
    zones_data = load_zones_data().get("zones", [])
    return [
        ZoneSummary(
            zone_id=z["zone_id"],
            name=z["name"],
            area=z["area"],
            center=z["center"],
            btp_rule=z["btp_rule"],
            slot_count=len(z.get("slots", [])),
        )
        for z in zones_data
    ]


@router.get("/slots", response_model=list[SlotStateResponse])
def list_slots(zone_id: Optional[str] = Query(default=None)) -> list[SlotStateResponse]:
    """Return live slot states, optionally filtered by zone_id."""
    conn = get_db()
    try:
        if zone_id:
            rows = conn.execute(
                "SELECT * FROM slot_states WHERE zone_id = ? ORDER BY slot_id",
                (zone_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM slot_states ORDER BY zone_id, slot_id"
            ).fetchall()
        enriched = enrich_slots_with_metadata([dict(r) for r in rows])
        return [SlotStateResponse(**item) for item in enriched]
    finally:
        conn.close()


@router.get("/metrics", response_model=MetricsResponse)
def get_metrics(zone_id: Optional[str] = Query(default=None)) -> MetricsResponse:
    """Return live occupancy and sustainability metrics (cruising mins & CO2 saved)."""
    conn = get_db()
    try:
        data = compute_metrics(conn, zone_id=zone_id)
        return MetricsResponse(**data)
    finally:
        conn.close()


@router.get("/analytics", response_model=AnalyticsResponse)
def get_analytics(zone_id: Optional[str] = Query(default=None)) -> AnalyticsResponse:
    """Return the 15 most recent slot flip events and per-zone occupancy breakdown."""
    zones_data = load_zones_data().get("zones", [])
    if zone_id is not None and not any(z["zone_id"] == zone_id for z in zones_data):
        raise HTTPException(status_code=404, detail=f"Unknown zone_id '{zone_id}'")

    conn = get_db()
    try:
        if zone_id:
            event_rows = conn.execute(
                """
                SELECT id, slot_id, zone_id, old_status, new_status, confidence, occurred_at
                FROM slot_events
                WHERE zone_id = ?
                ORDER BY id DESC
                LIMIT 15
                """,
                (zone_id,),
            ).fetchall()
        else:
            event_rows = conn.execute(
                """
                SELECT id, slot_id, zone_id, old_status, new_status, confidence, occurred_at
                FROM slot_events
                ORDER BY id DESC
                LIMIT 15
                """
            ).fetchall()

        target_zones = (
            [z for z in zones_data if z["zone_id"] == zone_id]
            if zone_id
            else zones_data
        )
        breakdown = []
        for z in target_zones:
            zm = compute_metrics(conn, zone_id=z["zone_id"])
            breakdown.append(
                ZoneOccupancyBreakdown(
                    zone_id=z["zone_id"],
                    zone_name=z["name"],
                    total_slots=zm["total_slots"],
                    free_slots=zm["free_slots"],
                    occupied_slots=zm["occupied_slots"],
                    occupancy_pct=zm["occupancy_pct"],
                    flips_today=zm["flips_today"],
                )
            )

        return AnalyticsResponse(
            zone_id=zone_id,
            recent_events=[SlotEventResponse(**dict(r)) for r in event_rows],
            zone_breakdown=breakdown,
        )
    finally:
        conn.close()


@router.post("/slots/update", response_model=SlotUpdateResponse)
async def update_slots(payload: SlotBatchUpdateRequest) -> SlotUpdateResponse:
    """Update slot states in SQLite, log flips in slot_events, and trigger WS hook."""
    conn = get_db()
    ts = now_ist_iso()
    flips_logged = 0

    try:
        for item in payload.slots:
            existing = conn.execute(
                "SELECT status FROM slot_states WHERE slot_id = ? AND zone_id = ?",
                (item.slot_id, payload.zone_id),
            ).fetchone()
            if existing is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Slot '{item.slot_id}' not found in zone '{payload.zone_id}'",
                )

            old_status = existing["status"]
            new_status = item.status
            vehicle_type = item.vehicle_type if new_status == "occupied" else None

            conn.execute(
                """
                UPDATE slot_states
                SET status = ?, confidence = ?, vehicle_type = ?, updated_at = ?
                WHERE slot_id = ? AND zone_id = ?
                """,
                (
                    new_status,
                    item.confidence,
                    vehicle_type,
                    ts,
                    item.slot_id,
                    payload.zone_id,
                ),
            )

            if old_status != new_status:
                conn.execute(
                    """
                    INSERT INTO slot_events (
                        slot_id, zone_id, old_status, new_status, confidence, occurred_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.slot_id,
                        payload.zone_id,
                        old_status,
                        new_status,
                        item.confidence,
                        ts,
                    ),
                )
                flips_logged += 1

        conn.commit()

        updated_rows = conn.execute(
            "SELECT * FROM slot_states WHERE zone_id = ? ORDER BY slot_id",
            (payload.zone_id,),
        ).fetchall()
        slots_dicts = enrich_slots_with_metadata([dict(r) for r in updated_rows])
        metrics_dict = compute_metrics(conn, zone_id=payload.zone_id)
    finally:
        conn.close()

    await ws_broadcast_hook(payload.zone_id, slots_dicts, metrics_dict)

    return SlotUpdateResponse(
        status="ok",
        zone_id=payload.zone_id,
        updated_count=len(payload.slots),
        flips_logged=flips_logged,
        slots=[SlotStateResponse(**s) for s in slots_dicts],
        metrics=MetricsResponse(**metrics_dict),
    )

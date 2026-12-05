"""Progressive 50m -> 100m -> +50m vehicle-fit parking slot search endpoint."""

from __future__ import annotations

import math
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query

from app.db import enrich_slots_with_metadata, get_db
from app.schemas import MatchedSlotResponse, SlotSearchResponse, VehicleType
from app.services.btp_rules import check_btp_compliance

router = APIRouter(prefix="/api", tags=["search"])

VEHICLE_FIT_MAP: dict[str, set[str]] = {
    "bike": {"2W", "compact_4w", "suv"},
    "sports_bike": {"2W", "compact_4w", "suv"},
    "compact_car": {"compact_4w", "suv"},
    "suv": {"suv"},
}


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in meters between two WGS84 coordinates."""
    earth_radius_m = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * earth_radius_m * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


@router.get("/slots/search", response_model=SlotSearchResponse)
def search_slots(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    vehicle_type: VehicleType = Query(default="compact_car"),
    sim_date: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    sim_time: Optional[str] = Query(default=None, pattern=r"^\d{2}:\d{2}$"),
) -> SlotSearchResponse:
    """Search free, vehicle-compatible, BTP-legal slots expanding 50m -> 100m -> +50m up to 500m."""
    allowed_sizes = VEHICLE_FIT_MAP[vehicle_type]

    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM slot_states ORDER BY zone_id, slot_id").fetchall()
        slots = enrich_slots_with_metadata([dict(r) for r in rows])
    finally:
        conn.close()

    compliance_cache: dict[tuple[str, str], dict[str, Any]] = {}
    eligible_candidates: list[dict[str, Any]] = []

    for slot in slots:
        distance_m = round(haversine_m(lat, lng, float(slot["lat"]), float(slot["lng"])), 1)
        if slot["status"] != "free":
            continue
        if slot["size_class"] not in allowed_sizes:
            continue

        key = (slot["zone_id"], slot["side"])
        if key not in compliance_cache:
            try:
                compliance_cache[key] = check_btp_compliance(
                    zone_id=slot["zone_id"],
                    side=slot["side"],
                    sim_date=sim_date,
                    sim_time=sim_time,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        verdict = compliance_cache[key]
        if not verdict["is_legal_now"]:
            continue

        candidate = dict(slot)
        candidate["distance_m"] = distance_m
        candidate["btp_warning_level"] = verdict["warning_level"]
        candidate["minutes_remaining"] = verdict["minutes_remaining"]
        candidate["rule_summary"] = verdict["rule_summary"]
        eligible_candidates.append(candidate)

    matched: list[dict[str, Any]] = []
    radius_used_m = 500

    for radius_m in range(50, 501, 50):
        within_radius = [c for c in eligible_candidates if c["distance_m"] <= radius_m]
        if within_radius:
            within_radius.sort(key=lambda item: item["distance_m"])
            matched = within_radius
            radius_used_m = radius_m
            break

    partner_shops_nearby: list[str] = []
    seen_shops: set[str] = set()
    for item in matched:
        shop = item.get("partner_shop")
        if shop and shop not in seen_shops:
            seen_shops.add(shop)
            partner_shops_nearby.append(shop)

    return SlotSearchResponse(
        radius_used_m=radius_used_m,
        vehicle_type=vehicle_type,
        matched_slots=[MatchedSlotResponse(**m) for m in matched],
        partner_shops_nearby=partner_shops_nearby,
        total_checked=len(slots),
    )

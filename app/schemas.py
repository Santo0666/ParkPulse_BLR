"""Strict Pydantic v2 schemas for ParkPulse BLR API requests and responses."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """Base model forbidding unexpected extra fields."""

    model_config = ConfigDict(extra="forbid")


class SlotUpdateItem(StrictModel):
    slot_id: str = Field(..., min_length=1, max_length=64)
    status: Literal["free", "occupied"]
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)
    vehicle_type: Optional[str] = Field(default=None, max_length=32)


class SlotBatchUpdateRequest(StrictModel):
    zone_id: str = Field(..., min_length=1, max_length=64)
    slots: list[SlotUpdateItem] = Field(..., min_length=1)


class ParkSessionRequest(StrictModel):
    zone_id: str = Field(..., min_length=1, max_length=64)
    slot_id: str = Field(..., min_length=1, max_length=64)
    side: Literal["left", "right"]
    sim_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    sim_time: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")


class HealthResponse(StrictModel):
    status: str
    zones_loaded: int
    slots_loaded: int
    privacy_mode: str


class ZoneBtpRule(StrictModel):
    rule_type: str
    legal_start: str
    legal_end: str
    odd_day_side: Optional[str] = None
    even_day_side: Optional[str] = None
    peak_ban_start: Optional[str] = None
    peak_ban_end: Optional[str] = None
    description: str


class ZoneSummary(StrictModel):
    zone_id: str
    name: str
    area: str
    center: list[float]
    btp_rule: ZoneBtpRule
    slot_count: int


class SlotStateResponse(StrictModel):
    slot_id: str
    zone_id: str
    side: Literal["left", "right"]
    lat: float
    lng: float
    vehicle_class: Literal["2W", "4W"]
    status: Literal["free", "occupied"]
    confidence: float
    vehicle_type: Optional[str] = None
    updated_at: str


class MetricsResponse(StrictModel):
    total_slots: int
    free_slots: int
    occupied_slots: int
    occupancy_pct: float
    flips_today: int
    cruising_mins_saved: float
    co2_kg_saved: float


class SlotUpdateResponse(StrictModel):
    status: str
    zone_id: str
    updated_count: int
    flips_logged: int
    slots: list[SlotStateResponse]
    metrics: MetricsResponse

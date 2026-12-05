"""Strict Pydantic v2 schemas for ParkPulse BLR API requests and responses."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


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
    size_class: Literal["2W", "compact_4w", "suv"] = "compact_4w"
    partner_shop: Optional[str] = None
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


VehicleType = Literal["bike", "sports_bike", "compact_car", "suv"]


class UserVehicleInput(StrictModel):
    label: str = Field(..., min_length=1, max_length=64)
    vehicle_type: VehicleType

    @field_validator("label")
    @classmethod
    def strip_label(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Vehicle label cannot be empty")
        return cleaned


class UserProfileUpsertRequest(StrictModel):
    email: str = Field(
        ...,
        min_length=3,
        max_length=128,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    phone: str = Field(
        ...,
        min_length=7,
        max_length=20,
        pattern=r"^[+\d][\d\s\-]{6,19}$",
    )
    vehicles: list[UserVehicleInput] = Field(..., max_length=20)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("phone")
    @classmethod
    def strip_phone(cls, v: str) -> str:
        return v.strip()


class UserVehicleResponse(StrictModel):
    id: int
    label: str
    vehicle_type: VehicleType


class UserProfileResponse(StrictModel):
    id: int
    email: str
    phone: str
    created_at: str
    vehicles: list[UserVehicleResponse]


class ComplianceCheckResponse(StrictModel):
    zone_id: str
    side: Literal["left", "right"]
    rule_type: str
    is_legal_now: bool
    warning_level: Literal["safe", "caution", "no_parking"]
    rule_summary: str
    next_cutoff_time: str
    cutoff_at: str
    minutes_remaining: int
    active_date_parity: Literal["odd", "even"]
    evaluated_at: str


class ParkSessionResponse(StrictModel):
    id: int
    zone_id: str
    slot_id: str
    side: Literal["left", "right"]
    parked_at: str
    cutoff_at: str
    rule_summary: str
    is_active: bool
    is_legal_now: Optional[bool] = None
    warning_level: Optional[Literal["safe", "caution", "no_parking"]] = None
    minutes_remaining: Optional[int] = None


class DeleteSessionResponse(StrictModel):
    status: str
    session_id: int
    is_active: bool


class MatchedSlotResponse(SlotStateResponse):
    distance_m: float
    btp_warning_level: Literal["safe", "caution", "no_parking"]
    minutes_remaining: int
    rule_summary: str


class SlotSearchResponse(StrictModel):
    radius_used_m: int
    vehicle_type: VehicleType
    matched_slots: list[MatchedSlotResponse]
    partner_shops_nearby: list[str]
    total_checked: int


class VisionFrameUploadResponse(StrictModel):
    status: str
    bytes_in_ram: int
    disk_storage_bytes: int
    last_frame_at: str


class VisionStatusResponse(StrictModel):
    status: str
    privacy_mode: str
    sample_interval_sec: float
    disk_storage_bytes: int
    dvr_archive_access: bool
    has_live_frame: bool
    last_frame_at: Optional[str] = None


class SlotEventResponse(StrictModel):
    id: int
    slot_id: str
    zone_id: str
    old_status: str
    new_status: str
    confidence: float
    occurred_at: str


class ZoneOccupancyBreakdown(StrictModel):
    zone_id: str
    zone_name: str
    total_slots: int
    free_slots: int
    occupied_slots: int
    occupancy_pct: float
    flips_today: int


class AnalyticsResponse(StrictModel):
    zone_id: Optional[str] = None
    recent_events: list[SlotEventResponse]
    zone_breakdown: list[ZoneOccupancyBreakdown]

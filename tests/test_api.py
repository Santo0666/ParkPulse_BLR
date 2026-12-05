"""Automated API, vehicle-fit search, BTP compliance, and privacy tests for ParkPulse BLR."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import vision_stream

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _snapshot_files(root: Path) -> set[Path]:
    """Collect all non-DB, non-cache files under a directory to assert zero disk writes."""
    ignored_dirs = {".git", ".venv", "__pycache__", ".pytest_cache"}
    files: set[Path] = set()
    for path in root.rglob("*"):
        if any(part in ignored_dirs for part in path.parts):
            continue
        if path.is_file() and not path.name.endswith((".db", ".db-wal", ".db-shm")):
            files.add(path.resolve())
    return files


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Create a FastAPI TestClient backed by an isolated temporary SQLite WAL database."""
    test_db = tmp_path / "test_parkpulse.db"
    monkeypatch.setenv("PARKPULSE_DB_PATH", str(test_db))

    # Reset in-RAM vision telemetry globals for test isolation
    vision_stream.latest_frame = None
    vision_stream.last_frame_at = None
    vision_stream.sample_interval_sec = 15.0

    with TestClient(app) as tc:
        yield tc

    vision_stream.latest_frame = None
    vision_stream.last_frame_at = None
    vision_stream.sample_interval_sec = 15.0


def test_health_and_initial_seed(client: TestClient) -> None:
    """GET /api/health confirms 3 zones, 18 slots, edge privacy mode, and security headers."""
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data == {
        "status": "ok",
        "zones_loaded": 3,
        "slots_loaded": 18,
        "privacy_mode": "edge_only_zero_disk_storage",
    }
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-parkpulse-privacy"] == "Edge-Only-15s-Zero-Frames-Stored"

    zones_resp = client.get("/api/zones")
    assert zones_resp.status_code == 200
    zones = zones_resp.json()
    assert len(zones) == 3
    assert sum(z["slot_count"] for z in zones) == 18

    slots_resp = client.get("/api/slots")
    assert slots_resp.status_code == 200
    slots = slots_resp.json()
    assert len(slots) == 18
    assert all("size_class" in s and "partner_shop" in s for s in slots)


def test_vehicle_fit_and_progressive_radius_expansion(client: TestClient) -> None:
    """Verify SUV skips 2W/compact_4w slots and radius expands 50m -> 100m -> 150m."""
    # 1. SUV search on odd date (Dec 5, left side legal) skips 50m compact_4w (IND12-S1)
    #    and 80m 2W (IND12-S3), matching only the 129m SUV bay (IND12-S2) at 150m.
    suv_resp = client.get(
        "/api/slots/search",
        params={
            "lat": 12.9718,
            "lng": 77.6412,
            "vehicle_type": "suv",
            "sim_date": "2026-12-05",
            "sim_time": "10:00",
        },
    )
    assert suv_resp.status_code == 200
    suv_data = suv_resp.json()
    assert suv_data["vehicle_type"] == "suv"
    assert suv_data["radius_used_m"] == 150
    assert suv_data["total_checked"] == 18
    assert len(suv_data["matched_slots"]) == 1
    assert suv_data["matched_slots"][0]["slot_id"] == "IND12-S2"
    assert suv_data["matched_slots"][0]["size_class"] == "suv"
    assert "Glen's Bakehouse" in suv_data["partner_shops_nearby"]
    assert all(
        slot["size_class"] not in {"2W", "compact_4w"}
        for slot in suv_data["matched_slots"]
    )

    # 2. Bike initially matches IND12-S1 (compact_4w, ~32m) within 50m
    bike_50 = client.get(
        "/api/slots/search",
        params={
            "lat": 12.9718,
            "lng": 77.6412,
            "vehicle_type": "bike",
            "sim_date": "2026-12-05",
            "sim_time": "10:00",
        },
    )
    assert bike_50.status_code == 200
    assert bike_50.json()["radius_used_m"] == 50
    assert bike_50.json()["matched_slots"][0]["slot_id"] == "IND12-S1"

    # 3. Occupy IND12-S1 (only free legal slot <= 50m) -> radius expands to 100m (IND12-S3)
    occupy_s1 = client.post(
        "/api/slots/update",
        json={
            "zone_id": "indiranagar-12th-main",
            "slots": [
                {
                    "slot_id": "IND12-S1",
                    "status": "occupied",
                    "confidence": 0.95,
                    "vehicle_type": "car",
                }
            ],
        },
    )
    assert occupy_s1.status_code == 200

    bike_100 = client.get(
        "/api/slots/search",
        params={
            "lat": 12.9718,
            "lng": 77.6412,
            "vehicle_type": "bike",
            "sim_date": "2026-12-05",
            "sim_time": "10:00",
        },
    )
    assert bike_100.status_code == 200
    bike_100_data = bike_100.json()
    assert bike_100_data["radius_used_m"] == 100
    assert [s["slot_id"] for s in bike_100_data["matched_slots"]] == ["IND12-S3"]

    # 4. Occupy IND12-S3 -> radius expands +50m to 150m (IND12-S2)
    occupy_s3 = client.post(
        "/api/slots/update",
        json={
            "zone_id": "indiranagar-12th-main",
            "slots": [
                {
                    "slot_id": "IND12-S3",
                    "status": "occupied",
                    "confidence": 0.92,
                    "vehicle_type": "motorcycle",
                }
            ],
        },
    )
    assert occupy_s3.status_code == 200

    bike_150 = client.get(
        "/api/slots/search",
        params={
            "lat": 12.9718,
            "lng": 77.6412,
            "vehicle_type": "bike",
            "sim_date": "2026-12-05",
            "sim_time": "10:00",
        },
    )
    assert bike_150.status_code == 200
    bike_150_data = bike_150.json()
    assert bike_150_data["radius_used_m"] == 150
    assert [s["slot_id"] for s in bike_150_data["matched_slots"]] == ["IND12-S2"]


def test_optional_garage_upsert_and_fetch(client: TestClient) -> None:
    """POST /api/users/profile & GET /api/users/profile/{email} upsert and return vehicles."""
    create_resp = client.post(
        "/api/users/profile",
        json={
            "email": "Ananya.BLR@Example.com",
            "phone": "+91 9845012345",
            "vehicles": [
                {"label": "Daily Commuter", "vehicle_type": "bike"},
                {"label": "Weekend Drive", "vehicle_type": "compact_car"},
            ],
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["email"] == "ananya.blr@example.com"
    assert created["phone"] == "+91 9845012345"
    assert len(created["vehicles"]) == 2
    assert [v["vehicle_type"] for v in created["vehicles"]] == ["bike", "compact_car"]

    # Upsert same email with updated phone and 3 vehicles
    update_resp = client.post(
        "/api/users/profile",
        json={
            "email": "ananya.blr@example.com",
            "phone": "+91 9845099999",
            "vehicles": [
                {"label": "City Scooter", "vehicle_type": "bike"},
                {"label": "Track Machine", "vehicle_type": "sports_bike"},
                {"label": "Family SUV", "vehicle_type": "suv"},
            ],
        },
    )
    assert update_resp.status_code == 200
    updated = update_resp.json()
    assert updated["id"] == created["id"]
    assert updated["phone"] == "+91 9845099999"
    assert len(updated["vehicles"]) == 3

    fetch_resp = client.get("/api/users/profile/ANANYA.BLR@example.com")
    assert fetch_resp.status_code == 200
    fetched = fetch_resp.json()
    assert fetched["phone"] == "+91 9845099999"
    assert [v["label"] for v in fetched["vehicles"]] == [
        "City Scooter",
        "Track Machine",
        "Family SUV",
    ]

    missing_resp = client.get("/api/users/profile/nobody@example.com")
    assert missing_resp.status_code == 404


def test_btp_odd_even_and_peak_cutoff(client: TestClient) -> None:
    """Verify odd/even parity (2026-12-05 vs 2026-12-06) and 17:50 caution vs 18:05 no_parking."""
    # Odd date: Dec 5 -> Left legal, Right no_parking
    odd_left = client.get(
        "/api/compliance/check",
        params={
            "zone_id": "indiranagar-12th-main",
            "side": "left",
            "sim_date": "2026-12-05",
            "sim_time": "10:00",
        },
    )
    assert odd_left.status_code == 200
    assert odd_left.json()["active_date_parity"] == "odd"
    assert odd_left.json()["is_legal_now"] is True
    assert odd_left.json()["warning_level"] == "safe"

    odd_right = client.get(
        "/api/compliance/check",
        params={
            "zone_id": "indiranagar-12th-main",
            "side": "right",
            "sim_date": "2026-12-05",
            "sim_time": "10:00",
        },
    )
    assert odd_right.status_code == 200
    assert odd_right.json()["is_legal_now"] is False
    assert odd_right.json()["warning_level"] == "no_parking"

    # Even date: Dec 6 -> Right legal, Left no_parking
    even_right = client.get(
        "/api/compliance/check",
        params={
            "zone_id": "indiranagar-12th-main",
            "side": "right",
            "sim_date": "2026-12-06",
            "sim_time": "10:00",
        },
    )
    assert even_right.status_code == 200
    assert even_right.json()["active_date_parity"] == "even"
    assert even_right.json()["is_legal_now"] is True
    assert even_right.json()["warning_level"] == "safe"

    even_left = client.get(
        "/api/compliance/check",
        params={
            "zone_id": "indiranagar-12th-main",
            "side": "left",
            "sim_date": "2026-12-06",
            "sim_time": "10:00",
        },
    )
    assert even_left.status_code == 200
    assert even_left.json()["is_legal_now"] is False
    assert even_left.json()["warning_level"] == "no_parking"

    # Cutoff caution at 17:50 vs post-cutoff no_parking at 18:05 (Indiranagar 12th Main)
    caution = client.get(
        "/api/compliance/check",
        params={
            "zone_id": "indiranagar-12th-main",
            "side": "left",
            "sim_date": "2026-12-05",
            "sim_time": "17:50",
        },
    )
    assert caution.status_code == 200
    assert caution.json()["is_legal_now"] is True
    assert caution.json()["warning_level"] == "caution"
    assert caution.json()["minutes_remaining"] == 10

    no_parking = client.get(
        "/api/compliance/check",
        params={
            "zone_id": "indiranagar-12th-main",
            "side": "left",
            "sim_date": "2026-12-05",
            "sim_time": "18:05",
        },
    )
    assert no_parking.status_code == 200
    assert no_parking.json()["is_legal_now"] is False
    assert no_parking.json()["warning_level"] == "no_parking"
    assert no_parking.json()["minutes_remaining"] == 0

    # Peak ban road (Indiranagar 100ft Rd: 17:00-21:00 ban)
    peak_ban = client.get(
        "/api/compliance/check",
        params={
            "zone_id": "indiranagar-100ft",
            "side": "right",
            "sim_date": "2026-12-05",
            "sim_time": "17:15",
        },
    )
    assert peak_ban.status_code == 200
    assert peak_ban.json()["is_legal_now"] is False
    assert peak_ban.json()["warning_level"] == "no_parking"


def test_slot_update_metrics_analytics_and_session_lifecycle(client: TestClient) -> None:
    """Verify slot flips flow to metrics/analytics and park/leave session lifecycle works."""
    before_metrics = client.get("/api/metrics", params={"zone_id": "indiranagar-12th-main"}).json()
    assert before_metrics["total_slots"] == 6
    assert before_metrics["flips_today"] == 0

    update_resp = client.post(
        "/api/slots/update",
        json={
            "zone_id": "indiranagar-12th-main",
            "slots": [
                {
                    "slot_id": "IND12-S1",
                    "status": "occupied",
                    "confidence": 0.96,
                    "vehicle_type": "car",
                },
                {
                    "slot_id": "IND12-S4",
                    "status": "free",
                    "confidence": 0.94,
                    "vehicle_type": None,
                },
            ],
        },
    )
    assert update_resp.status_code == 200
    update_data = update_resp.json()
    assert update_data["updated_count"] == 2
    assert update_data["flips_logged"] == 2

    after_metrics = client.get("/api/metrics", params={"zone_id": "indiranagar-12th-main"}).json()
    assert after_metrics["flips_today"] == 2
    assert after_metrics["cruising_mins_saved"] > before_metrics["cruising_mins_saved"]
    assert after_metrics["co2_kg_saved"] > before_metrics["co2_kg_saved"]

    analytics_resp = client.get("/api/analytics", params={"zone_id": "indiranagar-12th-main"})
    assert analytics_resp.status_code == 200
    analytics = analytics_resp.json()
    assert len(analytics["recent_events"]) == 2
    assert {e["slot_id"] for e in analytics["recent_events"]} == {"IND12-S1", "IND12-S4"}
    assert len(analytics["zone_breakdown"]) == 1
    assert analytics["zone_breakdown"][0]["flips_today"] == 2

    # Full park -> list -> leave session lifecycle
    park_resp = client.post(
        "/api/compliance/park",
        json={
            "zone_id": "indiranagar-12th-main",
            "slot_id": "IND12-S1",
            "side": "left",
            "sim_date": "2026-12-05",
            "sim_time": "17:45",
        },
    )
    assert park_resp.status_code == 200
    session = park_resp.json()
    session_id = session["id"]
    assert session["is_active"] is True
    assert session["minutes_remaining"] == 15

    active_list = client.get("/api/compliance/sessions").json()
    assert any(s["id"] == session_id and s["slot_id"] == "IND12-S1" for s in active_list)

    leave_resp = client.delete(f"/api/compliance/sessions/{session_id}")
    assert leave_resp.status_code == 200
    assert leave_resp.json() == {
        "status": "ok",
        "session_id": session_id,
        "is_active": False,
    }

    after_leave_list = client.get("/api/compliance/sessions").json()
    assert all(s["id"] != session_id for s in after_leave_list)

    missing_delete = client.delete("/api/compliance/sessions/999999")
    assert missing_delete.status_code == 404


def test_privacy_ram_only_frame_and_invalid_jpeg_rejected(
    client: TestClient, tmp_path: Path
) -> None:
    """POST /api/vision/frame keeps bytes in RAM only (0 files on disk) and enforces JPEG magic bytes."""
    project_before = _snapshot_files(PROJECT_ROOT)
    tmp_before = _snapshot_files(tmp_path)

    # Minimal valid JPEG bytes (SOI + APP0 + EOI)
    valid_jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    upload_resp = client.post(
        "/api/vision/frame",
        params={"interval_sec": 15},
        content=valid_jpeg,
        headers={"Content-Type": "image/jpeg"},
    )
    assert upload_resp.status_code == 200
    upload_data = upload_resp.json()
    assert upload_data["status"] == "ok"
    assert upload_data["bytes_in_ram"] == len(valid_jpeg)
    assert upload_data["disk_storage_bytes"] == 0
    assert vision_stream.latest_frame == valid_jpeg

    # Zero files created on disk in workspace or temp directory
    assert _snapshot_files(PROJECT_ROOT) == project_before
    assert _snapshot_files(tmp_path) == tmp_before

    status_resp = client.get("/api/vision/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["disk_storage_bytes"] == 0
    assert status_data["dvr_archive_access"] is False
    assert status_data["has_live_frame"] is True
    assert status_data["sample_interval_sec"] == 15.0

    # Invalid JPEG magic bytes -> 415
    bad_magic = client.post(
        "/api/vision/frame",
        content=b"\x89PNG\r\n\x1a\nFAKE_PNG",
        headers={"Content-Type": "image/png"},
    )
    assert bad_magic.status_code == 415

    # Empty payload -> 400
    empty_resp = client.post("/api/vision/frame", content=b"")
    assert empty_resp.status_code == 400

    # Oversized payload (> 512 KB) -> 413
    oversized = b"\xff\xd8\xff" + (b"\x00" * (512 * 1024))
    oversized_resp = client.post("/api/vision/frame", content=oversized)
    assert oversized_resp.status_code == 413


def test_unknown_zone_404_and_extra_fields_422(client: TestClient) -> None:
    """Unknown zone_id returns 404 and unexpected Pydantic extra fields return 422."""
    # Unknown zone_id -> 404 across endpoints
    assert (
        client.get(
            "/api/compliance/check",
            params={"zone_id": "unknown-zone-xyz", "side": "left"},
        ).status_code
        == 404
    )
    assert (
        client.get("/api/analytics", params={"zone_id": "unknown-zone-xyz"}).status_code
        == 404
    )
    assert (
        client.post(
            "/api/slots/update",
            json={
                "zone_id": "unknown-zone-xyz",
                "slots": [{"slot_id": "IND12-S1", "status": "occupied"}],
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/compliance/park",
            json={
                "zone_id": "unknown-zone-xyz",
                "slot_id": "IND12-S1",
                "side": "left",
            },
        ).status_code
        == 404
    )

    # Extra fields forbidden -> 422
    assert (
        client.post(
            "/api/slots/update",
            json={
                "zone_id": "indiranagar-12th-main",
                "slots": [
                    {
                        "slot_id": "IND12-S1",
                        "status": "occupied",
                        "license_plate": "KA01AB1234",
                    }
                ],
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/users/profile",
            json={
                "email": "test@example.com",
                "phone": "9845012345",
                "vehicles": [{"label": "Car", "vehicle_type": "compact_car"}],
                "unexpected_admin_flag": True,
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/compliance/park",
            json={
                "zone_id": "indiranagar-12th-main",
                "slot_id": "IND12-S1",
                "side": "left",
                "extra_field": "forbidden",
            },
        ).status_code
        == 422
    )


def test_websocket_initial_snapshot(client: TestClient) -> None:
    """WS /ws/slots sends an initial slot_update snapshot with all 18 slots and metrics."""
    with client.websocket_connect("/ws/slots") as ws:
        payload = ws.receive_json()
        assert payload["type"] == "slot_update"
        assert payload["zone_id"] == "all"
        assert len(payload["slots"]) == 18
        assert payload["metrics"]["total_slots"] == 18


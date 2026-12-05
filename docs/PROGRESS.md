# ParkPulse BLR — Build Progress & Handoff Log

## Prompt 1 — Member 1 (`m1-p1-core-backend`) — COMPLETED

### Files Created
- `requirements.txt` — Core dependencies (`fastapi`, `uvicorn[standard]`, `pydantic`, `websockets`, `opencv-python`, `ultralytics`, `numpy`, `httpx`, `pytest`).
- `.gitignore` — Ignores `.venv/`, `__pycache__/`, `*.db`, `*.db-wal`, `*.db-shm`, `vision/sample_videos/*.mp4`, `yolov8n.pt`, `.env`.
- `data/blr_zones.json` — 3 Bengaluru zones (`indiranagar-12th-main`, `indiranagar-100ft`, `koramangala-80ft`), 6 slots each (18 total), coordinates, `left`/`right` sides, `2W`/`4W` classes, and BTP rule configs.
- `app/db.py` — `IST` (`timezone(timedelta(hours=5, minutes=30))`), `get_db()`, `init_db()`, `load_zones_data()`, `now_ist_iso()`. Enables `PRAGMA journal_mode=WAL;` and `PRAGMA foreign_keys=ON;`, creates `slot_states`, `slot_events`, and `parking_sessions`, and auto-seeds `slot_states` from `data/blr_zones.json`.
- `app/schemas.py` — Strict Pydantic v2 models (`extra="forbid"`): `SlotUpdateItem`, `SlotBatchUpdateRequest`, `ParkSessionRequest`, `HealthResponse`, `ZoneSummary`, `SlotStateResponse`, `MetricsResponse`, `SlotUpdateResponse`.
- `app/services/metrics.py` — `compute_metrics(conn, zone_id=None)` computing occupancy, `flips_today`, `cruising_mins_saved` (`free_slots * 4.5 + flips_today * 3.0`), and `co2_kg_saved` (`round(cruising_mins_saved * 0.042, 2)`).
- `app/routers/zones.py` — `GET /api/health`, `GET /api/zones`, `GET /api/slots?zone_id=`, `GET /api/metrics?zone_id=`, `POST /api/slots/update` (with `ws_broadcast_hook`).
- `app/main.py` — FastAPI app with `lifespan` calling `init_db()`, `zones.router` mounted, and static files mounted at `/` (`app/static/index.html` placeholder).

### How to Run Locally
```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```
Server runs at `http://127.0.0.1:8000` (Swagger docs at `/docs`).

### Key Endpoint Payloads
- **`GET /api/health`**:
  `{"status": "ok", "zones_loaded": 3, "slots_loaded": 18, "privacy_mode": "edge_only_zero_disk_storage"}`
- **`GET /api/zones`**:
  List of zones with `zone_id`, `name`, `area`, `center` (`[lat, lng]`), `btp_rule`, `slot_count`.
- **`GET /api/slots?zone_id=indiranagar-12th-main`**:
  List of slot objects (`slot_id`, `zone_id`, `side`, `lat`, `lng`, `vehicle_class`, `status`, `confidence`, `vehicle_type`, `updated_at`).
- **`GET /api/metrics?zone_id=`**:
  `{"total_slots", "free_slots", "occupied_slots", "occupancy_pct", "flips_today", "cruising_mins_saved", "co2_kg_saved"}`
- **`POST /api/slots/update`**:
  Request:
  ```json
  {
    "zone_id": "indiranagar-12th-main",
    "slots": [
      {"slot_id": "IND12-S1", "status": "occupied", "confidence": 0.91, "vehicle_type": "car"}
    ]
  }
  ```
  Response: `{"status": "ok", "zone_id": "...", "updated_count": 1, "flips_logged": 1, "slots": [...], "metrics": {...}}`

### Handoff Notes for Member 2 (`m2-p1-btp-websockets`)
1. **WebSocket Hook in `app/routers/zones.py`**:
   - `zones.py` exposes a module-level async hook:
     `ws_broadcast_hook(zone_id: str, slots: list[dict], metrics: dict)`
   - In Prompt 2, you can either assign `zones.ws_broadcast_hook = your_broadcast_fn` during startup or import `ws_manager` inside `zones.py` to broadcast `{"type": "slot_update", "zone_id": zone_id, "slots": slots, "metrics": metrics, "timestamp": now_ist_iso()}`.
2. **Database & Timezone**:
   - Reuse `IST`, `get_db()`, `load_zones_data()`, and `now_ist_iso()` from `app/db.py`.
   - The `parking_sessions` table is already created in `init_db()`.
   - `ParkSessionRequest` is already defined in `app/schemas.py` (`zone_id`, `slot_id`, `side`, `sim_date`, `sim_time`).
3. **Router Registration**:
   - Register `compliance.router`, `ws.router`, and `vision_stream.router` in `app/main.py` **before** `app.mount("/", StaticFiles(...))` so API/WS routes are matched before static files.

---

## Prompt 2 — Member 2 (`m2-p1-btp-websockets`) — COMPLETED

### Files Created / Updated
- `data/blr_zones.json` — Enriched all 18 slots across the 3 Bengaluru zones with `size_class` (`"2W"`, `"compact_4w"`, `"suv"`) and `partner_shop` (e.g., `"Third Wave Coffee"`, `"Glen's Bakehouse"`, `"Truffles"`), and spread slot coordinates across ~32m–151m from each zone center for progressive `50m -> 100m -> 150m` search.
- `app/db.py` — Added `user_profiles` and `user_vehicles` (with `ON DELETE CASCADE`) to `init_db()`, plus `get_slot_metadata_map()` and `enrich_slots_with_metadata()`.
- `app/schemas.py` — Extended `SlotStateResponse` with `size_class` and `partner_shop`; added strict (`extra="forbid"`) schemas for user garage, BTP compliance, parking sessions, progressive slot search, and RAM-only vision telemetry.
- `app/services/btp_rules.py` — IST (`timezone(timedelta(hours=5, minutes=30))`) BTP compliance engine `check_btp_compliance(zone_id, side, sim_date=None, sim_time=None)` handling `odd_even_and_cutoff` and `peak_ban`.
- `app/routers/compliance.py` — `GET /api/compliance/check`, `POST /api/compliance/park`, `GET /api/compliance/sessions`, `DELETE /api/compliance/sessions/{id}`.
- `app/routers/users.py` — `POST /api/users/profile` (upsert profile + vehicles) and `GET /api/users/profile/{email}`.
- `app/routers/search.py` — `GET /api/slots/search` implementing Haversine progressive radius expansion (`50m -> 100m -> +50m` up to `500m`), vehicle-fit rules (`bike`/`sports_bike`, `compact_car`, `suv`), and BTP legality filtering.
- `app/services/ws_manager.py` & `app/routers/ws.py` — Async `ConnectionManager` and `WS /ws/slots` sending initial snapshot + metrics on connect and broadcasting live updates.
- `app/routers/vision_stream.py` — RAM-only `latest_frame` buffer (zero disk writes) with dark-navy OpenCV/NumPy placeholder JPEG (`POST /api/vision/frame`, `GET /api/vision/feed`, `GET /api/vision/status`).
- `app/routers/zones.py` — Merged `size_class` and `partner_shop` into `GET /api/slots` and `POST /api/slots/update`, and wired `ws_manager.broadcast_json(...)` into `ws_broadcast_hook`.
- `app/main.py` — Registered `zones`, `search`, `users`, `compliance`, `ws`, and `vision_stream` routers before static mount.

### New Endpoint Payloads
- **`GET /api/slots/search?lat=12.9718&lng=77.6412&vehicle_type=suv&sim_date=2026-12-05&sim_time=10:00`**:
  `{"radius_used_m": 150, "vehicle_type": "suv", "matched_slots": [...], "partner_shops_nearby": ["Glen's Bakehouse"], "total_checked": 18}`
- **`POST /api/users/profile`** / **`GET /api/users/profile/{email}`**:
  `{"id": 1, "email": "...", "phone": "...", "created_at": "...", "vehicles": [{"id": 1, "label": "...", "vehicle_type": "compact_car"}]}`
- **`GET /api/compliance/check?zone_id=indiranagar-12th-main&side=left&sim_date=2026-12-05&sim_time=10:00`**:
  `{"zone_id", "side", "rule_type", "is_legal_now", "warning_level", "rule_summary", "next_cutoff_time", "cutoff_at", "minutes_remaining", "active_date_parity", "evaluated_at"}`
- **`POST /api/compliance/park`**, **`GET /api/compliance/sessions`**, **`DELETE /api/compliance/sessions/{id}`**:
  Manages active SQLite `parking_sessions` rows for the compliance countdown timer.
- **`WS /ws/slots`**:
  Emits `{"type": "slot_update", "zone_id": "all" | "<zone_id>", "slots": [...], "metrics": {...}, "timestamp": "..."}`.
- **`GET /api/vision/status`**:
  `{"status": "ok", "privacy_mode": "edge_only_zero_disk_storage", "sample_interval_sec": 15.0, "disk_storage_bytes": 0, "dvr_archive_access": false, "has_live_frame": false, "last_frame_at": null}`

### Handoff Notes for Next Prompts
1. **Frontend (Member 3)**:
   - Use `/api/slots/search` for the 1-tap vehicle selector + progressive radius circle on Leaflet.
   - Connect `WS /ws/slots` for live slot updates and KPI metrics strip updates.
   - Connect `<img src="/api/vision/feed" />` and poll `/api/vision/status` for the live CCTV + privacy badge panel.
   - Use `/api/users/profile` for the optional "My Garage" modal and `/api/compliance/*` for BTP alerts & "I Parked Here" / "I Left" timer.
2. **Computer Vision Edge (Member 4)**:
   - Push slot flips to `POST /api/slots/update` and resized JPEG bytes (`width=640`) to `POST /api/vision/frame`.

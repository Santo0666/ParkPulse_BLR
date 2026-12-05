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

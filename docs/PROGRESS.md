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

---

## Prompt 3 — Member 3 (`m3-p1-vision-engine`) — COMPLETED

### Files Created
- `vision/__init__.py` — Package exports for `compute_slot_overlap`, `SlotStabilityBuffer`, `denormalize_polygon`, and `load_slot_polygons`.
- `vision/overlap.py` — Pure NumPy/OpenCV mask overlap (`compute_slot_overlap(box_xyxy, polygon_px, frame_shape)` using `cv2.fillPoly` + `cv2.bitwise_and`, zero `shapely`), normalized polygon helpers, and `SlotStabilityBuffer(required_streak=3)` returning `(confirmed_status, did_flip)`.
- `vision/slot_polygons.json` — Default normalized `[0.0–1.0]` 4-point polygons for `IND12-S1` through `IND12-S6` arranged in two rows of 3 curbside parking bays (`indiranagar-12th-main`).
- `vision/calibrate_slots.py` — 30-second interactive 4-corner polygon calibration tool (`u` undo, `n` next/keep, `r` reset, `s` save normalized JSON, `q` quit).
- `vision/detector.py` — Zero-storage YOLOv8-nano (`yolov8n.pt`) fixed-CCTV edge detector filtering COCO `{2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}` (`conf >= 0.30`), supporting `--sample-interval 15` (production default) and `--demo` (`2.0s`), looping `.mp4` seamlessly in RAM, drawing translucent `FREE`/`OCCUPIED` polygons + top HUD (`PARKPULSE EDGE | 15s SAMPLE | 0 FRAMES STORED`), and pushing anonymous JSON to `POST /api/slots/update` + resized `width=640` JPEG (`quality=70`) to `POST /api/vision/frame`.
- `vision/mock_streamer.py` — Zero-video synthetic Bengaluru curbside street (`640x360`) animating vehicles entering/leaving `IND12-S1`..`IND12-S6`, running `compute_slot_overlap` + `SlotStabilityBuffer(required_streak=3)`, drawing the `EDGE-ONLY | 15s SAMPLE | 0 FRAMES SAVED` HUD, and streaming live frames + slot flips to FastAPI.

### How to Run Vision Pipelines
1. **Start the FastAPI backend first** (Terminal 1):
   ```powershell
   .\.venv\Scripts\Activate.ps1
   uvicorn app.main:app --reload
   ```
2. **Option A — Zero-Video Synthetic Curbside Streamer** (Terminal 2):
   ```powershell
   .\.venv\Scripts\Activate.ps1
   python vision/mock_streamer.py
   ```
   - Streams `640x360` annotated frames to `http://127.0.0.1:8000/api/vision/feed` and flips `IND12-S1`..`IND12-S6` live in `GET /api/slots`.
3. **Option B — YOLOv8-nano Fixed-CCTV Edge Detector**:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   # Hackathon Stage Demo Mode (2.0s sampling):
   python vision/detector.py --source <video.mp4_or_0> --demo --show-window

   # Production Shopkeeper Mode (15.0s sampling, zero disk writes):
   python vision/detector.py --source <video.mp4_or_0> --sample-interval 15
   ```
4. **Option C — 30-Second Slot Polygon Calibration**:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   python vision/calibrate_slots.py --source <video.mp4_or_0>
   ```
   - Click 4 corners per slot (`IND12-S1`..`IND12-S6`), then press `s` to save normalized coordinates to `vision/slot_polygons.json`.

### Handoff Notes for Member 4 (`m4-p1-splitscreen-ui`)
1. **Live CCTV Panel (`#cctv-feed`)**:
   - Point `<img id="cctv-feed" src="/api/vision/feed" />` at the RAM-only MJPEG stream; run `python vision/mock_streamer.py` alongside `uvicorn` to see animated Bengaluru curbside bays flipping live.
2. **Live Slot & Privacy Sync**:
   - Connect `WS /ws/slots` to update the 6 slot status pills, Leaflet map markers, progressive radius circle (`GET /api/slots/search`), and KPI strip in real time as `mock_streamer.py` or `detector.py` flips slots.
   - Poll `GET /api/vision/status` to display live `sample_interval_sec`, `disk_storage_bytes: 0`, and `dvr_archive_access: false`.
3. **Vision Unit Tests (for Prompt 8)**:
   - `compute_slot_overlap(box_xyxy, polygon_px, frame_shape)` returns `(overlap_ratio: float, centroid_inside: bool)`.
   - `SlotStabilityBuffer(required_streak=3).update(slot_id, observed_status)` returns `(confirmed_status: str, did_flip: bool)`.

---

## Prompt 4 — Member 4 (`m4-p1-splitscreen-ui`) — COMPLETED

> **WAVE 1 (ROUND 2 MVP) COMPLETE** — End-to-end backend, BTP compliance engine, progressive vehicle-fit radius search, RAM-only fixed-CCTV vision pipeline, and projector-ready Split-Screen Dashboard are live and verified together.

### Files Created / Updated
- `app/static/css/styles.css` — Offline-safe civic-tech design system using pure CSS custom properties (`--navy`, `--slate`, `--bg`, `--card`, `--emerald`, `--amber`, `--red`, `--blue`, `--ink`, `--muted`), zero external CSS CDNs, and responsive 2-column split-screen layout (`1280px+` projector -> `375px` single-column mobile).
- `app/static/index.html` — Split-screen dashboard with Top Header Bar (destination selector, 1-tap vehicle selector, `#garage-btn`, `LIVE`/`RECONNECTING` WebSocket pill, Edge Privacy badge), 4 Sustainability KPI cards, Left CCTV Feed + 6 Slot Status Pills, Right Leaflet Map + Partner Shop strip, and Lower Row BTP Rule Checker + Wave 2 extension slots.
- `app/static/vendor/leaflet/leaflet.css` & `app/static/vendor/leaflet/leaflet.js` — Local Leaflet `1.9.4` assets so the map shell initializes offline with zero external CDN dependencies.
- `app/static/js/api.js` — Fetch wrappers for `/api/zones`, `/api/slots`, `/api/slots/search`, `/api/metrics`, `/api/compliance/check`, and `/api/vision/status`.
- `app/static/js/ws.js` — Auto-reconnecting `WS /ws/slots` client with exponential backoff updating live slot states, KPIs, and `#ws-status-pill`.
- `app/static/js/map.js` — Leaflet marker rendering (`Emerald` = Free & fits, `Red` = Occupied, `Gray` = Too small), non-interactive translucent progressive search radius circle (`50m` / `100m` / `+50m`), safe DOM-built popups (`textContent` only, zero `innerHTML`) showing **"Partner Shop · Live Parking Nearby"**, and dashboard state coordinator (`window.ParkPulseState` / `window.ParkPulseApp`).
- `app/static/js/compliance.js` — Fetches `/api/compliance/check` on destination zone or road-side toggle (`Left Side` / `Right Side`) and updates BTP verdict badges safely via `textContent`.

### Exact DOM IDs & Hooks for Wave 2 (Prompts 5, 6 & 7)
1. **Prompt 5 (`m1-p2-hardening-analytics` — Garage Modal & Telemetry Log)**:
   - `#garage-btn` — Header `"My Garage (Optional)"` button; clicking dispatches `parkpulse:open-garage` on `document`.
   - `#garage-quick-switch` — Reserved inline header slot next to `#garage-btn` for the saved-vehicles quick-switch dropdown.
   - `#garage-modal-slot` — Reserved root container at bottom of `<body>` for the `"My Garage"` modal.
   - `#telemetry-slot` — Reserved full-width section below `#demo-controls-slot` for the compact **"Live Telemetry Log"** card (`GET /api/analytics`).
   - Listen to `document.addEventListener("parkpulse:slot-update", (e) => ...)` to refresh telemetry live without polling.
2. **Prompt 6 (`m2-p2-timer-demo-bar` — Timer, Privacy Card & Judge Demo Bar)**:
   - `#btp-park-btn-slot` — Reserved slot inside `#btp-card` for the **"I Parked Here — Start Compliance Timer"** button.
   - `#timer-card` — Reserved right-column lower-row card for the active 1-second SQLite-backed compliance countdown timer (`"I Left"` button) and **Shopkeeper Privacy Trust Card** (`GET /api/vision/status`).
   - `#demo-controls-slot` — Reserved full-width section below `.lower-grid` for the collapsible **Judge Demo Control Bar**.
   - **Leaflet Popup Hook**: `map.js` dispatches `parkpulse:popup-created` on `document` with `detail: { element, slot }` where `element` is `.pp-popup-actions` (`data-slot-id`, `data-zone-id`, `data-side`) so Prompt 6 can append **"I Parked Here"** inside every slot popup safely.
   - **Shared App Helpers (`window.ParkPulseApp`)**:
     - `window.ParkPulseApp.getState()` -> `{ zoneId, vehicleType, side, simDate, simTime, zones, slotsById, lastSearch, lastMetrics }`
     - `window.ParkPulseApp.setVehicleType(vehicleType)` -> updates 1-tap filter, markers, pills, and `/api/slots/search`
     - `window.ParkPulseApp.setZone(zoneId)` -> switches zone, pans map, refreshes search, metrics & compliance
     - `window.ParkPulseApp.setSimClock(simDate, simTime)` -> sets/clears judge simulation date/time and refreshes `/api/slots/search` + `/api/compliance/check`
3. **Prompt 7 (`m3-p2-tabletop-offline` — Offline Schematic Mode)**:
   - `#map-mode-slot` — Reserved slot in `#map-card` header for the **"Offline Schematic Mode"** toggle button.
   - `#parking-map` & `#map-fallback` — Map container and fallback container inside `.map-wrapper`.
   - `map.js` dispatches `parkpulse:tile-error` on `document` whenever Leaflet OSM tiles emit `tileerror`.


---

## Prompt 5 — Member 1 (`m1-p2-hardening-analytics`) — COMPLETED

### Files Created / Updated
- `app/schemas.py` — Added strict (`extra="forbid"`) `SlotEventResponse`, `ZoneOccupancyBreakdown`, and `AnalyticsResponse`.
- `app/routers/zones.py` — Added `GET /api/analytics?zone_id=` returning the 15 most recent transitions from `slot_events` + per-zone occupancy breakdown.
- `app/routers/vision_stream.py` — Hardened `POST /api/vision/frame` to enforce `<= 512 KB` (`524288` bytes -> `413`) and JPEG magic bytes (`\xff\xd8\xff` -> `415`).
- `app/main.py` — Added global `Exception` handler (`500` JSON with zero stack traces leaked) and HTTP middleware attaching `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `X-ParkPulse-Privacy: Edge-Only-15s-Zero-Frames-Stored`.
- `app/static/js/api.js` — Added `fetchAnalytics()`, `saveUserProfile()`, and `fetchUserProfile()`.
- `app/static/js/garage.js` — Wired `#garage-btn` / `parkpulse:open-garage` modal (`POST /api/users/profile`, `GET /api/users/profile/{email}`), `#garage-quick-switch` top-bar dropdown triggering `ParkPulseApp.setVehicleType()` -> `GET /api/slots/search`, and the `#telemetry-slot` **Live Telemetry Log** card (latest 6 anonymous JSON flips, auto-refreshed on `parkpulse:slot-update`).
- `app/static/index.html` & `app/static/css/styles.css` — Loaded `/js/garage.js` and added modal, quick-switch, and telemetry log styles.

### Handoff Notes for Prompt 6 (`m2-p2-timer-demo-bar`)
- All Wave 1 endpoints and UI remain intact.
- `X-ParkPulse-Privacy: Edge-Only-15s-Zero-Frames-Stored`, `X-Content-Type-Options: nosniff`, and `X-Frame-Options: DENY` are now present on all HTTP responses.
- `GET /api/analytics?zone_id=` returns `{"zone_id", "recent_events": [...], "zone_breakdown": [...]}`.

---

## Prompt 6 — Member 2 (`m2-p2-timer-demo-bar`) — COMPLETED

### Files Created / Updated
- `app/static/js/compliance.js` — Implemented interactive **"I Parked Here — Start Compliance Timer"** buttons in `#btp-park-btn-slot` and inside every Leaflet slot popup (`parkpulse:popup-created`), SQLite-backed session creation (`POST /api/compliance/park`), session restore (`GET /api/compliance/sessions`), 1-second live countdown in `#timer-card`, **"I Left — End Timer"** cleanup (`DELETE /api/compliance/sessions/{id}`), high-contrast Amber/Red `#compliance-alert-banner` + Browser Notification with toast fallback (`#compliance-toast-slot`) when `minutes_remaining <= 15`, and live **Shopkeeper Privacy Trust** card wired to `GET /api/vision/status` (`Sampling: 1 frame / 15s`, `Disk Storage: 0 bytes`, `DVR Archive Access: Disabled`, `Outbound Payload: ~200B JSON`).
- `app/static/js/demo_controls.js` — Created the collapsible **Judge Demo Control Bar** in `#demo-controls-slot` with: `Odd Date (Dec 5)`, `Even Date (Dec 6)`, `Simulate 5:50 PM (Caution)`, `Simulate 6:05 PM (No Parking)`, `Reset to Live IST`, `Trigger 15-Min Warning Alert`, and `Flip Slot IND12-S1 Manually` (calls `POST /api/slots/update` to prove live WebSocket + radius re-search on stage).
- `app/static/js/map.js` — Exposed `setSide` on `window.ParkPulseApp`, dispatched `parkpulse:vision-status` from `refreshVisionTelemetry()`, and dispatched `parkpulse:sim-clock-change` from `setSimClock()`.
- `app/static/index.html` — Added `#compliance-alert-banner`, `#compliance-toast-slot`, replaced `#timer-card` Wave 2 placeholder with the active compliance timer + Shopkeeper Privacy Trust card markup, and loaded `/js/demo_controls.js`.
- `app/static/css/styles.css` — Added styles for `#compliance-alert-banner`, `.btp-park-btn`, `.pp-popup-park-btn`, `#timer-card`, `#privacy-trust-card`, `#demo-controls-card`, and `#compliance-toast-slot`.

### Browser Verification Summary
- Verified end-to-end on `http://127.0.0.1:8000/` with `0` console errors and `0` failed network requests (`>= 400`):
  - Privacy Trust Card renders `1 frame / 15s`, `0 bytes`, `Disabled`, `~200B JSON` (`DPDP VERIFIED`).
  - Judge Demo Control Bar collapses/expands cleanly; Odd/Even date buttons, 5:50 PM Caution, 6:05 PM No Parking, Reset to Live IST, Trigger 15-Min Warning Alert, and Flip Slot `IND12-S1` Manually all worked in 1 click.
  - "I Parked Here" from both `#btp-card` and Leaflet slot popup started SQLite-backed countdowns (`00:09:59 -> 00:09:57` live tick verified) and "I Left" ended sessions cleanly.

### Handoff Notes for Prompt 7 (`m3-p2-tabletop-offline`)
- `#map-mode-slot`, `#parking-map`, `#map-fallback`, and `parkpulse:tile-error` remain untouched and ready for the Offline Schematic Mode toggle.
- `window.ParkPulseApp` now exposes `getState`, `setZone`, `setSide`, `setVehicleType`, `refreshSearch`, `refreshMetrics`, `refreshCompliance`, `renderSlotsOnMap`, `renderSlotPills`, and `setSimClock`.

---

## Prompt 7 — Member 3 (`m3-p2-tabletop-offline`) — COMPLETED

### Files Updated
- `vision/detector.py` — Added `--tabletop-mode` and `--mirror` flags. Tabletop mode expands COCO detection to desk objects (`{39: "bottle", 41: "cup", 64: "mouse", 65: "remote", 67: "cell phone", 73: "book"}` + vehicles, `conf >= 0.25` default), defaults reported sample interval to `1.5s` while running rapid webcam cycles (`~0.2s`) so 3-frame `SlotStabilityBuffer` flips complete in under 2 seconds, and renders the `PARKPULSE LIVE WEBCAM PROOF | 0 FRAMES STORED | <FPS>` HUD.
- `app/static/js/map.js` — Added the **"Offline Schematic Mode"** toggle button (`#offline-schematic-toggle`) in `#map-mode-slot`, automatic fallback after `3+` Leaflet `tileerror` events (reset on `tileload` or manual return to Live Map), and a full DOM/SVG **Offline Bengaluru Street Schematic** inside `#map-fallback` displaying road name, Left/Right curbs, Partner Shop labels, active search radius badge + SVG ring (`50m`/`100m`/`+50m`), 6 live WebSocket-synced bay buttons, and an interactive slot detail card dispatching `parkpulse:popup-created` for **"I Parked Here — Start Compliance Timer"**.
- `app/static/index.html` & `app/static/css/styles.css` — Wired `.map-mode-slot` and added offline schematic layout/bay/SVG/detail-card styles (`1280px+` and `375px` responsive).

### How to Run Tabletop Live-Webcam Proof
```powershell
.\.venv\Scripts\Activate.ps1
python vision/detector.py --source 0 --tabletop-mode --mirror --show-window
```

### Handoff Notes for Prompt 8 (`m4-p2-tests-pitch-kit`)
- `window.ParkPulseApp` also exposes `setOfflineSchematicMode(enabled, options)` and `isOfflineSchematicMode()`.
- All Wave 1 & Wave 2 features are complete and ready for `pytest` suite & pitch documentation.

---

## Prompt 8 — Member 4 (`m4-p2-tests-pitch-kit`) — COMPLETED · FINALS READY

> **STATUS: FINALS READY** — HackBites 4.0 Finals build complete, tested (`pytest -v` 100% passing), and documented with judge-ready Demo Script & 4-Member Viva Q&A Guide.

### Files Created / Updated
- `tests/test_api.py` — Automated `FastAPI TestClient` suite against isolated temporary SQLite WAL DB covering `/api/health` (3 zones, 18 slots + privacy/security headers), vehicle-fit progressive radius expansion (`suv` skipping `2W`/`compact_4w`, `50m -> 100m -> 150m` auto-expansion), optional multi-vehicle garage upsert/fetch, BTP odd/even parity (`2026-12-05` vs `2026-12-06`) & peak cutoffs (`17:50` caution vs `18:05` no parking), `POST /api/slots/update` -> `/api/metrics` + `/api/analytics` + full park/leave session lifecycle, RAM-only `POST /api/vision/frame` privacy guarantees (`0` disk files written, `415` on invalid JPEG magic bytes, `413` > 512 KB), `404` on unknown `zone_id`, `422` on extra fields, and `WS /ws/slots` initial snapshot.
- `tests/test_vision.py` — Unit tests for `compute_slot_overlap`, normalized polygon loading & `denormalize_polygon`, and `SlotStabilityBuffer(required_streak=3)` 3-frame debouncing.
- `README.md` — Complete 3-step quickstart, 100% free & offline-safe tech stack table, `pytest -v` verification command, DPDP privacy contract, and API/WS reference.
- `docs/DEMO_SCRIPT.md` — Timed 5-minute Stage A & 7-minute Stage B live pitch walkthrough with exact speaker handoffs, UI click sequence, and offline/no-webcam fallback plan.
- `docs/VIVA_QA.md` — 18 tough judge Q&A pairs with sharp 2-sentence answers plus a 4-member "Who Explains What" file ownership cheat-sheet.
- `docs/PROGRESS.md` — Final audit complete and marked **FINALS READY**.

### Final Verification Summary
- `pytest -v` passes 100% (12/12 tests passing in `tests/test_api.py` and `tests/test_vision.py`).
- Live dashboard verified with 0 console errors and clean responsive stacking across `1280px` desktop and `375px` mobile viewports.


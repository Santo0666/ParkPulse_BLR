# ParkPulse BLR — 4-Member Viva Q&A & Judge Defense Guide

---

## Part 1: "Who Explains What" Cheat-Sheet (4-Member Ownership Map)

| Team Member | Core Ownership | Exact Files Owned | Primary Viva Topics |
|---|---|---|---|
| **Member 1** | **Core Backend, SQLite WAL, Metrics & Privacy Hardening** | `app/db.py`, `app/main.py`, `app/schemas.py`, `app/routers/zones.py`, `app/services/metrics.py`, `app/routers/vision_stream.py` (security/size guards), `app/static/js/garage.js`, `requirements.txt` | SQLite WAL concurrency, Pydantic `extra="forbid"` validation, security/privacy HTTP headers, cruising/CO2 metrics formula, Live Telemetry Log & Garage UI |
| **Member 2** | **BTP Rule Engine, Progressive Radius Search, WebSockets & Timer** | `app/services/btp_rules.py`, `app/routers/search.py`, `app/routers/compliance.py`, `app/routers/users.py`, `app/routers/ws.py`, `app/services/ws_manager.py`, `data/blr_zones.json`, `app/static/js/compliance.js`, `app/static/js/demo_controls.js` | IST odd/even & peak-ban engine (no `ZoneInfo`), Haversine `50m -> 100m -> +50m` vehicle-fit search, WebSocket broadcast lifecycle, SQLite compliance countdown & 15-min alert |
| **Member 3** | **Edge Computer Vision & Offline Street Schematic** | `vision/overlap.py`, `vision/detector.py`, `vision/calibrate_slots.py`, `vision/mock_streamer.py`, `vision/slot_polygons.json`, `app/static/js/map.js` (Offline Schematic Mode) | `YOLOv8-nano` edge sampling (`15s` prod / `2s` demo / `--tabletop-mode`), pure NumPy/OpenCV mask intersection (no `shapely`), 3-frame `SlotStabilityBuffer`, 30-sec calibration, Offline Schematic fallback |
| **Member 4** | **Split-Screen UI/UX, Live Leaflet Map, Tests & Pitch Kit** | `app/static/index.html`, `app/static/css/styles.css`, `app/static/js/map.js`, `app/static/js/ws.js`, `app/static/js/api.js`, `app/static/vendor/leaflet/*`, `tests/test_api.py`, `tests/test_vision.py`, `README.md`, `docs/DEMO_SCRIPT.md`, `docs/VIVA_QA.md`, `docs/PROGRESS.md` | Responsive `1280px -> 375px` civic-tech layout, XSS-safe `textContent` DOM rendering, Partner Shop badges, `pytest` API/vision/privacy verification, overall pitch & architecture flow |

---

## Part 2: 18 Tough Judge Questions & Sharp 2-Sentence Answers

### Q1. "You won't get government / BTP CCTV access—how will this ever deploy?"
**Answer (Member 3 / Member 1):** We do not rely on government CCTV feeds at all; ParkPulse BLR partners directly with street-facing commercial shopkeepers (cafés, pharmacies, bakeries) whose existing exterior cameras already overlook curbside bays. Each shopkeeper opts in by pointing our lightweight edge script at their live camera stream while keeping 100% ownership of their premises and DVR.

### Q2. "Why would shopkeepers share their CCTV feed with you for free?"
**Answer (Member 4 / Member 2):** Participating storefronts get a free **"Partner Shop · Live Parking Nearby"** badge directly inside our search results and map popups (e.g., *Third Wave Coffee*, *Glen's Bakehouse*), funneling drivers who just found a parking spot straight to their door. They buy zero new hardware, expose zero stored video, and gain measurable walk-in footfall in congested retail corridors like 12th Main.

### Q3. "Doesn't running YOLOv8 need a huge GPU server to cover all of Bengaluru?"
**Answer (Member 3):** No—inference runs at the **edge** on `YOLOv8-nano` (only `6.2 MB`), sampling **1 single frame every 15 seconds** per camera (`~0.067 FPS`), which easily runs on a standard laptop CPU, mini-PC, or Raspberry Pi-class edge box. Our central FastAPI server never decodes video; it only receives tiny **~200-byte JSON state flips** when a slot actually changes state.

### Q4. "How do you measure exact vehicle dimensions in meters from a 2D monocular CCTV camera?"
**Answer (Member 2 / Member 3):** We deliberately avoid error-prone 2D-to-3D homography or depth estimation in production. Instead, each curbside bay is pre-tagged once during our 30-second setup with a physical `size_class` (`2W`, `compact_4w`, or `suv`), and the driver's 1-tap vehicle selector filters compatibility deterministically (`bike` fits all; `compact_car` fits `compact_4w` + `suv`; `suv` fits `suv` only).

### Q5. "Are BTP ASTraM or Bengaluru Safe City cameras direct competitors?"
**Answer (Member 2 / Member 4):** No—Safe City and ASTraM focus on macro junction traffic enforcement, violation challans, and corridor congestion analytics, not hyper-local curbside slot discovery for commuters. ParkPulse BLR is a **last-50-meter** commuter and merchant layer that enforces BTP's own odd/even and peak-hour rules proactively *before* a citizen gets fined or towed.

### Q6. "How are you compliant with India's DPDP Act (Digital Personal Data Protection)?"
**Answer (Member 1):** By strict **Privacy-by-Design**: our edge node never touches shopkeeper recorded DVR archives (`dvr_archive_access: false`), never runs ANPR/license-plate or facial recognition, and writes **zero bytes of video or images to disk** (`disk_storage_bytes: 0`). Even the optional live MJPEG preview (`POST /api/vision/frame`) overwrites a single `<= 512 KB` in-RAM byte buffer (`latest_frame`) and never persists personal media.

### Q7. "What stops a driver's location or personal data from being tracked?"
**Answer (Member 2 / Member 1):** ParkPulse BLR uses **zero background GPS tracking**—drivers simply pick their destination corridor on demand and tap their vehicle class with no forced login. Even our **"My Garage"** multi-vehicle profile is completely optional, and all API schemas enforce Pydantic `extra="forbid"` so unintended tracking fields are rejected with HTTP `422`.

### Q8. "What happens if a pedestrian walks through a parking bay or a bus drives past the camera?"
**Answer (Member 3):** Two safeguards prevent false flips: first, `detector.py` filters strictly for vehicle COCO classes (`car`, `motorcycle`, `bus`, `truck`) and checks polygon area overlap (`overlap_ratio`) + centroid containment (`compute_slot_overlap`); second, `SlotStabilityBuffer(required_streak=3)` requires **3 consecutive agreeing frames** before emitting a state flip. A passing vehicle or pedestrian triggers at most one sample and is ignored.

### Q9. "Why did you write custom NumPy/OpenCV mask overlap instead of using `shapely`?"
**Answer (Member 3):** `shapely` introduces GEOS C-library build friction across Windows/ARM edge nodes and adds unnecessary overhead for rasterized bounding boxes. Using OpenCV `cv2.fillPoly` + `cv2.bitwise_and` on `uint8` masks runs in milliseconds with zero extra dependencies (`tests/test_vision.py` verifies exact ratios and edge cases).

### Q10. "Why `15 seconds` per frame—won't you miss cars parking in real time?"
**Answer (Member 3 / Member 1):** Curbside parking events last minutes to hours, not milliseconds—a `15s` edge sample cuts compute and bandwidth by **99.7%** compared to 25 FPS video while still catching arrivals within seconds. For live stage demos, `--demo` (`2.0s`) or `--tabletop-mode` (`~0.2s` cycle) proves real-time responsiveness without changing any architecture.

### Q11. "How does progressive radius search work if everything near the café is full?"
**Answer (Member 2):** `GET /api/slots/search` computes Haversine distance from the destination center, filters out occupied bays, bays smaller than the user's vehicle (`size_class`), and bays illegal under current IST BTP rules, then scans `50m` first. If zero eligible bays exist, it automatically expands to `100m`, then `+50m` steps up to `500m`, returning `radius_used_m` so the UI updates both the KPI card and the blue map radius circle.

### Q12. "What happens if a driver parks legally at 5:40 PM and forgets BTP's 6:00 PM cutoff?"
**Answer (Member 2):** Clicking **"I Parked Here — Start Compliance Timer"** saves an active session in SQLite (`parking_sessions`) with the exact IST `cutoff_at` timestamp. A 1-second live countdown runs in the dashboard, and as soon as `minutes_remaining <= 15`, a high-contrast Amber/Red banner plus Browser Notification/toast warns the driver to move their car before towing begins.

### Q13. "Why SQLite instead of PostgreSQL, and doesn't SQLite lock under concurrent WebSocket + Vision writes?"
**Answer (Member 1):** We enable `PRAGMA journal_mode=WAL;` and `PRAGMA foreign_keys=ON;` in `app/db.py`, allowing concurrent non-blocking reads across API/WebSocket clients alongside serialized writes from edge nodes. For a 3-zone / 18-bay hackathon deployment—or single-corridor edge hub—SQLite WAL gives zero-config reliability and sub-millisecond reads, while our clean SQL + FastAPI layer can swap to Postgres/TimescaleDB cleanly later.

### Q14. "Why Vanilla JS and local Leaflet instead of React, Tailwind, or Google Maps?"
**Answer (Member 4):** Zero npm build steps, zero paid API keys, and 100% resilience on unreliable hackathon Wi-Fi. By bundling `leaflet.css`/`leaflet.js` locally in `app/static/vendor/leaflet/` and rendering all dynamic API strings with `textContent` (never `innerHTML`), the UI is fast, XSS-safe, and easy for every team member to debug and explain.

### Q15. "What happens if OpenStreetMap tiles fail to load during a live demo or on patchy 4G?"
**Answer (Member 3 / Member 4):** `app/static/js/map.js` listens for Leaflet `tileerror` events and automatically switches to our **Offline Bengaluru Street Schematic** after `3+` tile failures (also toggleable anytime via **Offline Schematic Mode**). Drivers still see Left/Right curbs, Partner Shop names, live WebSocket bay colors, the active search radius ring, and the **"I Parked Here"** compliance trigger.

### Q16. "How do you validate that `POST /api/vision/frame` isn't abused with giant payloads or fake files?"
**Answer (Member 1):** `app/routers/vision_stream.py` enforces a strict `512 KB` (`524288` bytes) ceiling (`HTTP 413`), rejects empty payloads (`HTTP 400`), and verifies JPEG magic bytes (`\xff\xd8\xff`, returning `HTTP 415` otherwise). Combined with `X-Content-Type-Options: nosniff` and `X-Frame-Options: DENY` headers, non-JPEG payloads cannot pollute RAM or browsers.

### Q17. "How are your sustainability metrics (`Cruising Mins Saved` and `CO2 Avoided`) calculated?"
**Answer (Member 1):** `app/services/metrics.py` derives live savings transparently from observed zone availability and daily slot turnovers (`cruising_mins_saved = free_slots * 4.5 + flips_today * 3.0`, and `co2_kg_saved = round(cruising_mins_saved * 0.042, 2)` based on urban idling fuel consumption). Every real-time `POST /api/slots/update` immediately updates both the KPI strip and `/api/analytics`.

### Q18. "What if a shopkeeper shifts their camera angle or paints a new curb bay?"
**Answer (Member 3):** `vision/slot_polygons.json` stores resolution-independent **normalized `[0.0–1.0]` coordinates**, and `vision/calibrate_slots.py` lets an installer click 4 corners per bay on a live frame in under 30 seconds to re-save the polygons with zero code changes.

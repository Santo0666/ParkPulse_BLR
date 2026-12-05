# ParkPulse BLR

**Privacy-First Fixed-CCTV Curbside Parking & BTP Compliance Engine**  
Built for **HackBites 4.0 Finals** (Dept. of ISE, GAT, Bengaluru) · **Theme:** Connectivity (Primary) + Sustainability (Secondary)

ParkPulse BLR turns existing street-facing shopkeeper CCTV cameras into zero-hardware, DPDP-compliant curbside parking sensors. Using `YOLOv8-nano` + NumPy/OpenCV polygon overlap at the edge, it emits anonymous ~200-byte JSON state updates over WebSockets to a split-screen Bengaluru parking dashboard featuring **vehicle-fit progressive radius search** (`50m -> 100m -> +50m`), **Bengaluru Traffic Police (BTP) odd/even & peak-hour enforcement**, **Partner Shop footfall badges**, and an **Offline Bengaluru Street Schematic** fallback.

---

## Quick Start (3 Steps)

### 1. Clone & Install Dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Start the FastAPI + WebSocket Server
```powershell
uvicorn app.main:app --reload
```
Open **`http://127.0.0.1:8000`** in your browser (interactive OpenAPI docs at `http://127.0.0.1:8000/docs`).  
On startup, `app/db.py` initializes `parkpulse.db` in SQLite WAL mode and seeds **3 Bengaluru zones** (`indiranagar-12th-main`, `indiranagar-100ft`, `koramangala-80ft`) with **18 parking bays**.

### 3. Start the Live Vision Streamer (Terminal 2)
Choose any mode depending on your setup:

- **Option A — Zero-Video Synthetic Curbside Streamer (Offline / No Camera Needed):**
  ```powershell
  python vision/mock_streamer.py
  ```
- **Option B — Live Webcam Tabletop Proof (Stage Demo):**
  ```powershell
  python vision/detector.py --source 0 --tabletop-mode --mirror --show-window
  ```
- **Option C — Production Shopkeeper Edge Mode (`15s` sampling, zero disk storage):**
  ```powershell
  python vision/detector.py --source <video.mp4_or_rtsp> --sample-interval 15
  ```
  *(Pass `--demo` for `2.0s` stage demo sampling, or run `python vision/calibrate_slots.py --source <video_or_0>` to click-calibrate custom 4-corner slot polygons in 30 seconds.)*

---

## Automated Verification (`pytest`)

Run the full API, BTP compliance, progressive search, privacy, and vision math test suite:

```powershell
pytest -v
```

Covers:
- `tests/test_api.py` — Health/seed counts (`3` zones, `18` slots), vehicle-fit progressive radius search (`50m -> 100m -> 150m`, `suv` skipping `2W`/`compact_4w`), optional multi-vehicle garage upsert/fetch, BTP odd/even parity (`2026-12-05` vs `2026-12-06`) & peak cutoffs (`17:50` caution vs `18:05` no parking), slot updates -> metrics/analytics, full park/leave SQLite session lifecycle, RAM-only `POST /api/vision/frame` privacy guarantees (`0` bytes written to disk, `415` on invalid JPEG magic bytes), `404` on unknown zones, and `422` on extra Pydantic fields.
- `tests/test_vision.py` — Pure NumPy/OpenCV `compute_slot_overlap` math, normalized polygon loading/denormalization, and `SlotStabilityBuffer(required_streak=3)` debouncing.

---

## 100% Free & Offline-Safe Tech Stack

| Layer | Locked Technology | Purpose |
|---|---|---|
| **Frontend** | HTML5 + Pure Modern CSS (Custom Properties) + Vanilla JS (ES Modules) | Zero npm/build step, responsive `1280px+` projector to `375px` mobile, `textContent`-only DOM rendering |
| **Map & Offline Fallback** | Local Leaflet `1.9.4` + OpenStreetMap Tiles + DOM/SVG Offline Street Schematic | 100% free (zero API keys); auto-switches to Offline Schematic on `3+` tile errors or 1-click toggle |
| **Backend** | Python 3.11+ · FastAPI · Uvicorn (`uvicorn[standard]`) · WebSockets | Async REST APIs, `/ws/slots` live push, strict Pydantic v2 (`extra="forbid"`) |
| **Database** | SQLite3 (`parkpulse.db`, `PRAGMA journal_mode=WAL`) | Zero external DB server; stores slot states, flip events, compliance timers, and optional garage |
| **Computer Vision** | OpenCV (`opencv-python`) + YOLOv8-nano (`ultralytics`) + NumPy | Runs on standard laptop CPU; pure NumPy/OpenCV mask intersection (no `shapely`) |
| **HTTP Client** | `httpx` | Used by edge detector/mock streamer and `pytest` |
| **Alerts** | Browser Notification API + In-App Banner & Toast | Zero-cost 15-minute pre-cutoff BTP overstay warnings |
| **Testing** | `pytest` + FastAPI `TestClient` | Isolated temporary SQLite DB verification |

---

## Privacy-by-Design Contract (DPDP-Compliant)

1. **15-Second Edge Sampling:** Shopkeeper nodes sample 1 live frame every `15s` in production (`2s` in `--demo` mode) — never continuous cloud video streaming.
2. **Zero Disk Storage & Zero DVR Access:** Raw frames, faces, and license plates are never saved to disk (`disk_storage_bytes: 0`) and recorded DVR archives are never touched (`dvr_archive_access: false`).
3. **RAM-Only MJPEG Buffer:** `POST /api/vision/frame` enforces `<= 512 KB` and JPEG magic bytes (`\xff\xd8\xff`), overwriting a single in-RAM byte buffer (`latest_frame`) for live preview.
4. **Zero Background GPS:** Drivers search destinations on demand with 1-tap vehicle selection (`bike`, `sports_bike`, `compact_car`, `suv`) or optional saved garage.

---

## API & WebSocket Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Service health, zone/slot counts (`3` / `18`), and privacy mode |
| `GET` | `/api/zones` | All 3 Bengaluru zones with centers and BTP rule definitions |
| `GET` | `/api/slots?zone_id=` | Live slots enriched with `size_class` (`2W`, `compact_4w`, `suv`) and `partner_shop` |
| `POST` | `/api/slots/update` | Batch update slot states, log transitions in `slot_events`, broadcast on `/ws/slots` |
| `GET` | `/api/slots/search` | Progressive `50m -> 100m -> +50m` (up to `500m`) vehicle-fit + BTP-legal Haversine search |
| `POST` | `/api/users/profile` | Optional multi-vehicle garage upsert (`email`, `phone`, `vehicles[]`) |
| `GET` | `/api/users/profile/{email}` | Fetch saved multi-vehicle garage profile |
| `GET` | `/api/metrics?zone_id=` | Occupancy %, daily flips, estimated cruising minutes & CO2 saved |
| `GET` | `/api/analytics?zone_id=` | Last 15 slot transitions and per-zone occupancy breakdown |
| `GET` | `/api/compliance/check` | IST odd/even & peak-hour BTP verdict (`safe` / `caution` / `no_parking`) |
| `POST` | `/api/compliance/park` | Start an active SQLite compliance countdown timer |
| `GET` | `/api/compliance/sessions` | List active parking compliance sessions |
| `DELETE` | `/api/compliance/sessions/{id}` | End active compliance timer (`"I Left — End Timer"`) |
| `POST` | `/api/vision/frame` | Upload JPEG bytes (`<= 512 KB`, `\xff\xd8\xff`) to RAM-only buffer |
| `GET` | `/api/vision/feed` | Live `multipart/x-mixed-replace` MJPEG stream from RAM |
| `GET` | `/api/vision/status` | Privacy telemetry (`sample_interval_sec`, `disk_storage_bytes: 0`, `dvr_archive_access: false`) |
| `WS` | `/ws/slots` | Live `slot_update` broadcasts (slots + sustainability metrics) |

---

## Project Structure

```text
ParkPulse_BLR/
├── app/
│   ├── main.py                  # FastAPI entrypoint, security/privacy headers, static mount
│   ├── db.py                    # SQLite WAL setup, schema creation, blr_zones.json seeding
│   ├── schemas.py               # Strict Pydantic v2 schemas (extra="forbid")
│   ├── routers/                 # zones, search, users, compliance, ws, vision_stream
│   ├── services/                # btp_rules (IST), metrics, ws_manager
│   └── static/                  # Split-screen dashboard (index.html, css/, js/, local leaflet)
├── vision/
│   ├── overlap.py               # NumPy/OpenCV mask overlap + 3-frame SlotStabilityBuffer
│   ├── detector.py              # YOLOv8-nano edge detector (15s prod / 2s demo / --tabletop-mode)
│   ├── calibrate_slots.py       # 30-second 4-corner polygon calibration tool
│   ├── mock_streamer.py         # Zero-video synthetic Bengaluru street streamer
│   └── slot_polygons.json       # Normalized [0.0-1.0] polygons for 6 slots
├── data/
│   └── blr_zones.json           # 3 Bengaluru zones, 18 slots, size_class, partner_shop, BTP rules
├── tests/
│   ├── test_api.py              # FastAPI TestClient suite (API, search, BTP, garage, privacy)
│   └── test_vision.py           # Vision overlap & stability buffer unit tests
└── docs/
    ├── parkpulse_blr_master_dev_prompt.md
    ├── PROGRESS.md
    ├── DEMO_SCRIPT.md
    └── VIVA_QA.md
```

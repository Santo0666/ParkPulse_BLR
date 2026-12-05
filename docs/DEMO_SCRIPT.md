# ParkPulse BLR — Timed Stage Demo Script (HackBites 4.0 Finals)

> **Pre-Flight Checklist (Run 2 Minutes Before Stepping On Stage)**
> 1. **Terminal 1:** `.\.venv\Scripts\Activate.ps1; uvicorn app.main:app --reload`
> 2. **Terminal 2:** `.\.venv\Scripts\Activate.ps1; python vision/mock_streamer.py` *(keep Terminal 3 ready with `python vision/detector.py --source 0 --tabletop-mode --mirror --show-window` for Stage B live webcam proof)*
> 3. **Browser (`1280x800` projector):** Open `http://127.0.0.1:8000` — confirm **`LIVE`** green WebSocket pill and animated street CCTV feed on the left card.
> 4. **Verify Reset:** Click **Reset to Live IST** in the **Judge Demo Control Bar** if prior test clicks are active.

---

## Stage A — Crisp 5-Minute Finals Pitch & Live Demo

| Time | Beat | Speaker | Exact Clicks / Terminal Actions | Key Talking Point |
|---|---|---|---|---|
| **0:00 – 0:40** | **Hook & Problem** | **Member 1** | Keep dashboard visible at `1280px` split-screen. Point to the 4 KPI cards (`Free Slots Now`, `Active Search Radius`, `Est. Cruising Mins Saved`, `Est. CO2 Avoided (kg)`). | *"In Indiranagar and Koramangala, drivers burn 15–20 minutes cruising blind—and then still get towed by BTP odd/even rules. ParkPulse BLR turns existing shopfront CCTV into zero-hardware parking sensors."* |
| **0:40 – 1:30** | **1. Destination + 1-Tap Vehicle Search (`50m -> 100m`)** | **Member 4** | 1. Ensure **Destination** = `Indiranagar 12th Main`.<br>2. Click **`Odd Date (Dec 5)`** in the Judge Demo Control Bar (so Left side is legal).<br>3. Click **`Bike`** (or **`Compact Car`**) -> highlight `Active Search Radius: 50m` (`IND12-S1` matches inside the blue circle).<br>4. Click **`Flip Slot IND12-S1 Manually`** -> watch `IND12-S1` turn **OCCUPIED (Red)** and `Active Search Radius` automatically expand from **`50m` -> `100m`** (matching `IND12-S3` for Bike, or `150m` for Compact Car/SUV).<br>5. Click **`SUV`** -> show `IND12-S1` (`compact_4w`) and `IND12-S3` (`2W`) turn **Gray (`TOO SMALL`)**, matching only the `suv` bay (`IND12-S2`). | *"Zero forced signup, zero background GPS. Pre-tagged slot size classes (`2W`, `compact_4w`, `suv`) eliminate fragile camera-depth math, and our Haversine engine automatically widens `50m -> 100m -> +50m` when close bays fill up."* |
| **1:30 – 2:15** | **2. Live CCTV + Map Flip & Partner Shop Badge** | **Member 3 & Member 4** | 1. Point to the left card (**Live Fixed-CCTV Vision Feed**): synthetic vehicles enter/exit `IND12-S1`..`IND12-S6`, 3-frame stability buffer flips polygons **Green (`FREE`) / Red (`OCCUPIED`)**, and `Live Slot Telemetry (6 Bays)` pills + Leaflet markers update instantaneously over `/ws/slots`.<br>2. Click a green marker (`IND12-S2` or `IND12-S1`) on the Leaflet map -> point to **"Partner Shop · Live Parking Nearby"** (`Glen's Bakehouse`, `Third Wave Coffee`) and the `#partner-shops-bar` strip below the map. | *"Why do shopkeepers plug in? Zero hardware cost, and every free bay promotes their storefront as a Partner Shop—turning curb availability into paying walk-in footfall."* |
| **2:15 – 3:15** | **3. Odd/Even BTP Check + 15-Min Warning** | **Member 2** | 1. In **BTP Curbside Rule Checker**, toggle **`Left Side`** vs **`Right Side`** with **`Odd Date (Dec 5)`** active -> Left is **`LEGAL`**, Right is **`NO PARKING`**.<br>2. Click **`Even Date (Dec 6)`** -> verdict flips immediately (Right legal, Left no parking).<br>3. Click **`Simulate 5:50 PM (Caution)`** -> badge turns Amber (`10 min remaining` before `18:00` IST cutoff).<br>4. Click **`I Parked Here — Start Compliance Timer`** -> show live SQLite countdown in **Compliance Timer & Edge Privacy**.<br>5. Click **`Trigger 15-Min Warning Alert`** -> high-contrast `#compliance-alert-banner` fires at the top; click **`Simulate 6:05 PM (No Parking)`** to show post-cutoff tow risk, then **`I Left — End Timer`**. | *"BTP rules are baked into IST without fragile timezone dependencies. Drivers get an active countdown and 15-minute overstay alert before a tow truck arrives."* |
| **3:15 – 4:05** | **4. 15s Edge Privacy Proof & Telemetry** | **Member 1 & Member 3** | 1. Point to top-right pill (`15s Edge Sample · 0 Frames Stored`) and **Shopkeeper Privacy Trust** card (`Sampling: 1 frame / 15s`, `Disk Storage: 0 bytes`, `DVR Archive Access: Disabled`, `Outbound Payload: ~200B JSON`).<br>2. Scroll slightly to **Live Telemetry Log** (`#telemetry-slot`) showing only anonymous JSON slot flips (`slot_id`, `old_status -> new_status`, `confidence`)—zero images, zero faces, zero plates. | *"We never touch shopkeeper DVR archives and never write a single frame to disk. Everything stays in a single overwriting RAM buffer, emitting ~200-byte anonymous state flips."* |
| **4:05 – 4:40** | **5. Offline Schematic Fallback** | **Member 3** | Click **`Offline Schematic Mode`** button in the map card header -> Leaflet swaps instantaneously to the DOM/SVG **Offline Bengaluru Street Schematic** showing Left/Right curbs, Partner Shop names, active `50m/100m/150m` radius ring, and clickable bays with **`I Parked Here`**. | *"If venue Wi-Fi or map tiles drop (`3+` tile errors), ParkPulse auto-switches to an offline vector street schematic—zero cloud dependency."* |
| **4:40 – 5:00** | **Wrap & Proof** | **Member 4** | Briefly mention `pytest -v` (100% passing API, radius search, BTP, privacy & vision suite) and invite judge questions. | *"Zero new hardware, 100% DPDP-compliant edge AI, live BTP compliance, and verified by automated `pytest` tests."* |

---

## Stage B — Extended 7-Minute Deep-Dive Walkthrough

Follow the **Stage A** sequence for the first 4 minutes, then use the extra **2 minutes** for live hardware/code proof:

| Time | Extra Stage B Segment | Speaker | Exact Actions |
|---|---|---|---|
| **4:05 – 5:20** | **Live Tabletop Webcam Edge AI Proof** | **Member 3** | 1. Stop `mock_streamer.py` (`Ctrl+C`) in Terminal 2.<br>2. Run: `python vision/detector.py --source 0 --tabletop-mode --mirror --show-window`<br>3. Hold a **phone, coffee cup, or water bottle** over a calibrated slot zone on the desk/tabletop.<br>4. Point out the HUD (`PARKPULSE LIVE WEBCAM PROOF \| 0 FRAMES STORED`) and watch the 3-frame `SlotStabilityBuffer` flip the dashboard bay **Red (`OCCUPIED`)** in `< 2s`, then remove the object to flip it **Green (`FREE`)**. |
| **5:20 – 6:10** | **Optional Multi-Vehicle Garage & Zone Switching** | **Member 1 & Member 2** | 1. Click **`My Garage (Optional)`** in the header (`#garage-btn`), load or save a profile with a **Bike** + **Family SUV**, and switch vehicles from the top-bar `#garage-quick-switch` dropdown.<br>2. Switch **Destination** dropdown to **`Indiranagar 100ft Rd`** -> show `peak_ban` (`17:00-21:00` IST no-parking ban) vs `odd_even_and_cutoff` on **`Koramangala 80ft Rd`**. |
| **6:10 – 7:00** | **Automated Test Proof & Offline Fallback** | **Member 4** | 1. Toggle **`Offline Schematic Mode`** in `#map-card` to prove tile-free resilience.<br>2. Show `pytest -v` passing 100% in Terminal (proving `0` disk writes during `/api/vision/frame`, `415` on non-JPEG bytes, `422` on extra fields, progressive radius math, and 3-frame overlap debouncing). |

---

## Emergency Fallback Plan (If Anything Misbehaves On Stage)

1. **No Webcam / Poor Lighting for Stage B Tabletop Mode:** Keep `python vision/mock_streamer.py` running—it exercises the exact same `compute_slot_overlap` + `SlotStabilityBuffer(required_streak=3)` + `POST /api/vision/frame` + `POST /api/slots/update` pipeline without camera hardware.
2. **Venue Wi-Fi Drops / OSM Tiles Blank:** Click **`Offline Schematic Mode`** (or wait 3 tile errors for auto-fallback) so the full interactive street schematic stays crisp on the projector.
3. **Need Deterministic Slot Flip:** Use **`Flip Slot IND12-S1 Manually`** inside the **Judge Demo Control Bar**—it hits the real `POST /api/slots/update` endpoint and triggers real WebSocket + radius re-search updates.

"""Zero-video synthetic Bengaluru curbside street streamer (640x360, RAM-only).

Generates an animated top-down Bengaluru street with 6 curbside parking bays
(IND12-S1 through IND12-S6), runs real mask-overlap + 3-frame stability buffering,
draws the Edge Privacy HUD, and pushes live frames & anonymous JSON updates to
FastAPI without writing a single byte to disk.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import time
from typing import Optional

import cv2
import httpx
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from vision.overlap import (
    DEFAULT_POLYGONS_PATH,
    SlotStabilityBuffer,
    compute_slot_overlap,
    denormalize_polygon,
    load_slot_polygons,
)

IST = timezone(timedelta(hours=5, minutes=30))
FRAME_W = 640
FRAME_H = 360

SLOT_METADATA: dict[str, dict[str, object]] = {
    "IND12-S1": {"row": "top", "shop": "Third Wave", "size": "4W", "vehicle": "car", "color": (210, 140, 50)},
    "IND12-S2": {"row": "top", "shop": "Glen's", "size": "SUV", "vehicle": "car", "color": (225, 225, 232)},
    "IND12-S3": {"row": "top", "shop": "Araku", "size": "2W", "vehicle": "motorcycle", "color": (90, 190, 245)},
    "IND12-S4": {"row": "bottom", "shop": "Toit", "size": "4W", "vehicle": "car", "color": (165, 195, 70)},
    "IND12-S5": {"row": "bottom", "shop": "3rd Wave", "size": "2W", "vehicle": "motorcycle", "color": (80, 120, 235)},
    "IND12-S6": {"row": "bottom", "shop": "Truffles", "size": "SUV", "vehicle": "car", "color": (130, 110, 220)},
}


@dataclass
class VehicleActor:
    """Animated synthetic vehicle moving between roadway lane and parking bay."""

    slot_id: str
    vehicle_type: str
    color_bgr: tuple[int, int, int]
    parked_center: tuple[float, float]
    lane_y: float
    size_wh: tuple[int, int]
    state: str = "absent"  # parked | entering | leaving | absent
    progress: float = 0.0
    confidence: float = 0.92

    def step(self, dt_progress: float) -> None:
        if self.state == "entering":
            self.progress = min(1.0, self.progress + dt_progress)
            if self.progress >= 1.0:
                self.state = "parked"
        elif self.state == "leaving":
            self.progress = min(1.0, self.progress + dt_progress)
            if self.progress >= 1.0:
                self.state = "absent"

    def current_box(self) -> Optional[list[float]]:
        """Return [x1, y1, x2, y2] if vehicle is visible in frame, else None."""
        if self.state == "absent":
            return None

        px, py = self.parked_center
        w, h = self.size_wh

        if self.state == "parked":
            cx, cy = px, py
        elif self.state == "entering":
            # Drive in along lane from left edge then pull into bay
            t = self.progress
            if t < 0.55:
                u = t / 0.55
                cx = -w + (px + w) * u
                cy = self.lane_y
            else:
                u = (t - 0.55) / 0.45
                cx = px
                cy = self.lane_y + (py - self.lane_y) * u
        else:  # leaving
            t = self.progress
            if t < 0.45:
                u = t / 0.45
                cx = px
                cy = py + (self.lane_y - py) * u
            else:
                u = (t - 0.45) / 0.55
                cx = px + (FRAME_W + w - px) * u
                cy = self.lane_y

        return [cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0]


def _format_interval_label(interval_sec: float) -> str:
    if float(interval_sec).is_integer():
        return f"{int(interval_sec)}s"
    return f"{interval_sec:.1f}s"


def _draw_street_background(canvas: np.ndarray) -> None:
    """Draw a clean top-down Bengaluru 12th Main curbside roadway background."""
    # Asphalt road surface
    canvas[:, :] = (54, 41, 30)

    # Top and bottom footpaths / shopfront curbs
    cv2.rectangle(canvas, (0, 30), (FRAME_W, 56), (78, 86, 98), -1)
    cv2.line(canvas, (0, 56), (FRAME_W, 56), (203, 213, 225), 2)

    cv2.rectangle(canvas, (0, 318), (FRAME_W, FRAME_H), (78, 86, 98), -1)
    cv2.line(canvas, (0, 318), (FRAME_W, 318), (203, 213, 225), 2)

    # Dashed center lane divider
    lane_y = 187
    for x in range(10, FRAME_W, 34):
        cv2.line(canvas, (x, lane_y), (min(x + 18, FRAME_W), lane_y), (148, 163, 184), 2)

    # Roadway context label
    cv2.putText(
        canvas,
        "INDIRANAGAR 12TH MAIN · CURBSIDE CAM 01",
        (160, 178),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        (148, 163, 184),
        1,
        cv2.LINE_AA,
    )


def _draw_vehicle(canvas: np.ndarray, box_xyxy: list[float], actor: VehicleActor) -> None:
    """Draw a top-down synthetic car or motorcycle plus detection bounding box."""
    x1, y1, x2, y2 = [int(round(v)) for v in box_xyxy]
    if x2 <= 0 or x1 >= FRAME_W:
        return

    cx1, cy1 = max(0, x1), max(30, y1)
    cx2, cy2 = min(FRAME_W - 1, x2), min(FRAME_H - 1, y2)
    if cx2 <= cx1 or cy2 <= cy1:
        return

    body_color = actor.color_bgr
    if actor.vehicle_type == "motorcycle":
        # Compact two-wheeler silhouette
        mx = (cx1 + cx2) // 2
        cv2.rectangle(canvas, (mx - 18, cy1 + 4), (mx + 18, cy2 - 4), body_color, -1)
        cv2.rectangle(canvas, (mx - 6, cy1 + 2), (mx + 6, cy2 - 2), (30, 41, 59), -1)
        cv2.circle(canvas, (mx - 14, (cy1 + cy2) // 2), 4, (15, 23, 42), -1)
        cv2.circle(canvas, (mx + 14, (cy1 + cy2) // 2), 4, (15, 23, 42), -1)
    else:
        # Top-down 4-wheeler chassis + windshield + lights
        cv2.rectangle(canvas, (cx1 + 3, cy1 + 3), (cx2 - 3, cy2 - 3), body_color, -1)
        cv2.rectangle(canvas, (cx1 + 3, cy1 + 3), (cx2 - 3, cy2 - 3), (241, 245, 249), 1)
        cabin_pad_x = max(8, (cx2 - cx1) // 5)
        cabin_pad_y = max(5, (cy2 - cy1) // 6)
        cv2.rectangle(
            canvas,
            (cx1 + cabin_pad_x, cy1 + cabin_pad_y),
            (cx2 - cabin_pad_x, cy2 - cabin_pad_y),
            (30, 41, 59),
            -1,
        )
        # Headlights
        cv2.rectangle(canvas, (cx2 - 6, cy1 + 6), (cx2 - 3, cy1 + 12), (180, 245, 255), -1)
        cv2.rectangle(canvas, (cx2 - 6, cy2 - 12), (cx2 - 3, cy2 - 6), (180, 245, 255), -1)

    # Anonymous YOLO-style bounding box
    cv2.rectangle(canvas, (cx1, cy1), (cx2, cy2), (11, 158, 245), 2)
    cv2.putText(
        canvas,
        f"{actor.vehicle_type} {actor.confidence:.2f}",
        (cx1, max(44, cy1 - 5)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.38,
        (11, 158, 245),
        1,
        cv2.LINE_AA,
    )


def _render_frame(
    polygons_px: dict[str, np.ndarray],
    slot_states: dict[str, dict[str, object]],
    actors: dict[str, VehicleActor],
    sample_interval: float,
) -> np.ndarray:
    """Render annotated 640x360 synthetic curbside street frame purely in RAM."""
    canvas = np.zeros((FRAME_H, FRAME_W, 3), dtype=np.uint8)
    _draw_street_background(canvas)

    # Translucent polygon status fills
    overlay = canvas.copy()
    for slot_id, pts in polygons_px.items():
        is_occupied = slot_states.get(slot_id, {}).get("status") == "occupied"
        color = (68, 68, 239) if is_occupied else (129, 185, 16)
        cv2.fillPoly(overlay, [pts], color)
    cv2.addWeighted(overlay, 0.28, canvas, 0.72, 0, canvas)

    # Draw vehicles on top of bay paint
    for actor in actors.values():
        box = actor.current_box()
        if box is not None:
            _draw_vehicle(canvas, box, actor)

    # Crisp bay outlines, shop badges & slot labels
    for slot_id, pts in polygons_px.items():
        meta = SLOT_METADATA.get(slot_id, {})
        is_occupied = slot_states.get(slot_id, {}).get("status") == "occupied"
        color = (68, 68, 239) if is_occupied else (129, 185, 16)
        status_label = "OCCUPIED" if is_occupied else "FREE"
        cv2.polylines(canvas, [pts], isClosed=True, color=color, thickness=2)

        x_min = int(np.min(pts[:, 0]))
        y_min = int(np.min(pts[:, 1]))
        y_max = int(np.max(pts[:, 1]))

        shop = str(meta.get("shop", ""))
        size_tag = str(meta.get("size", "4W"))
        if meta.get("row") == "top":
            cv2.putText(
                canvas,
                f"{shop} ({size_tag})",
                (x_min + 2, 48),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.36,
                (248, 250, 252),
                1,
                cv2.LINE_AA,
            )
            pill_y = y_max + 15
        else:
            cv2.putText(
                canvas,
                f"{shop} ({size_tag})",
                (x_min + 2, 338),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.36,
                (248, 250, 252),
                1,
                cv2.LINE_AA,
            )
            pill_y = y_min - 6

        cv2.rectangle(canvas, (x_min, pill_y - 12), (x_min + 132, pill_y + 3), (15, 23, 42), -1)
        cv2.putText(
            canvas,
            f"{slot_id} {status_label}",
            (x_min + 4, pill_y - 1),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.36,
            color,
            1,
            cv2.LINE_AA,
        )

    # Top Edge Privacy HUD bar
    cv2.rectangle(canvas, (0, 0), (FRAME_W, 30), (42, 23, 15), -1)
    interval_label = _format_interval_label(sample_interval)
    hud_left = f"EDGE-ONLY | {interval_label} SAMPLE | 0 FRAMES SAVED"
    cv2.putText(
        canvas,
        hud_left,
        (10, 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.50,
        (129, 185, 16),
        2,
        cv2.LINE_AA,
    )
    ist_clock = datetime.now(IST).strftime("%H:%M:%S IST")
    cv2.putText(
        canvas,
        f"{ist_clock} · LIVE",
        (492, 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        (248, 250, 252),
        1,
        cv2.LINE_AA,
    )
    return canvas


def _build_actors(polygons_px: dict[str, np.ndarray]) -> dict[str, VehicleActor]:
    """Initialize 6 synthetic vehicles aligned with slot_polygons.json."""
    actors: dict[str, VehicleActor] = {}
    # Start IND12-S4 occupied (matches blr_zones.json initial seed) and others free.
    for slot_id, pts in polygons_px.items():
        meta = SLOT_METADATA.get(slot_id, {})
        cx = float(np.mean(pts[:, 0]))
        cy = float(np.mean(pts[:, 1]))
        is_2w = meta.get("vehicle") == "motorcycle"
        size_wh = (64, 34) if is_2w else (112, 56)
        initial_state = "parked" if slot_id == "IND12-S4" else "absent"
        actors[slot_id] = VehicleActor(
            slot_id=slot_id,
            vehicle_type=str(meta.get("vehicle", "car")),
            color_bgr=meta.get("color", (200, 200, 200)),  # type: ignore[arg-type]
            parked_center=(cx, cy),
            lane_y=187.0,
            size_wh=size_wh,
            state=initial_state,
            progress=1.0 if initial_state == "parked" else 0.0,
            confidence=0.89 if is_2w else 0.93,
        )
    return actors


def run_mock_streamer(
    api_url: str,
    zone_id: str,
    fps: float,
    flip_interval: float,
    sample_interval: float,
    iou_threshold: float,
    polygons_path: Path,
    show_window: bool,
    max_frames: int = 0,
) -> None:
    """Run synthetic curbside animation streaming MJPEG + slot flips to FastAPI."""
    norm_polygons = load_slot_polygons(polygons_path, zone_id=zone_id)
    polygons_px = {
        slot_id: denormalize_polygon(pts, (FRAME_H, FRAME_W, 3))
        for slot_id, pts in norm_polygons.items()
    }
    ordered_slots = list(polygons_px.keys())
    actors = _build_actors(polygons_px)

    initial_states = {
        sid: ("occupied" if actors[sid].state == "parked" else "free")
        for sid in ordered_slots
    }
    stability = SlotStabilityBuffer(
        required_streak=3, default_status="free", initial_states=initial_states
    )

    api_base = api_url.rstrip("/")
    frame_delay = 1.0 / max(1.0, fps)
    dt_progress = min(0.25, max(0.08, frame_delay / 1.4))
    next_event_at = time.monotonic() + 0.6  # Trigger first bay animation quickly
    event_cursor = 0
    frame_count = 0

    print(
        f"[mock_streamer] Streaming synthetic {FRAME_W}x{FRAME_H} Bengaluru street -> {api_base} "
        f"(zone={zone_id}, flip_interval={flip_interval}s, sample_hud={sample_interval}s)"
    )

    try:
        with httpx.Client(timeout=3.0) as client:
            while max_frames <= 0 or frame_count < max_frames:
                tick_start = time.monotonic()

                # Trigger next realistic vehicle arrival or departure
                if tick_start >= next_event_at and ordered_slots:
                    target_sid = ordered_slots[event_cursor % len(ordered_slots)]
                    target_actor = actors[target_sid]
                    if target_actor.state == "absent":
                        target_actor.state = "entering"
                        target_actor.progress = 0.0
                    elif target_actor.state == "parked":
                        target_actor.state = "leaving"
                        target_actor.progress = 0.0
                    event_cursor += 1
                    next_event_at = tick_start + flip_interval

                # Advance vehicle animations
                active_boxes: list[tuple[VehicleActor, list[float]]] = []
                for actor in actors.values():
                    actor.step(dt_progress)
                    box = actor.current_box()
                    if box is not None:
                        active_boxes.append((actor, box))

                # Evaluate mask overlap + 3-frame stability buffer
                slot_states: dict[str, dict[str, object]] = {}
                changed_slots: list[dict[str, object]] = []

                for slot_id in ordered_slots:
                    poly_px = polygons_px[slot_id]
                    best_ratio = 0.0
                    best_vehicle: Optional[str] = None
                    best_conf = 0.95
                    occupied_hit = False

                    for actor, box in active_boxes:
                        ratio, centroid_inside = compute_slot_overlap(
                            box, poly_px, (FRAME_H, FRAME_W, 3)
                        )
                        if ratio >= iou_threshold or centroid_inside:
                            occupied_hit = True
                            if ratio >= best_ratio:
                                best_ratio = ratio
                                best_vehicle = actor.vehicle_type
                                best_conf = actor.confidence

                    observed = "occupied" if occupied_hit else "free"
                    confirmed, did_flip = stability.update(slot_id, observed)

                    item: dict[str, object] = {
                        "slot_id": slot_id,
                        "status": confirmed,
                        "confidence": round(best_conf if confirmed == "occupied" else 0.95, 3),
                        "vehicle_type": best_vehicle if confirmed == "occupied" else None,
                    }
                    slot_states[slot_id] = item
                    if did_flip:
                        changed_slots.append(item)

                frame = _render_frame(
                    polygons_px=polygons_px,
                    slot_states=slot_states,
                    actors=actors,
                    sample_interval=sample_interval,
                )

                ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if not ok:
                    raise RuntimeError("Failed to encode synthetic frame in RAM")
                jpeg_bytes = encoded.tobytes()

                try:
                    client.post(
                        f"{api_base}/api/vision/frame",
                        params={"interval_sec": sample_interval},
                        content=jpeg_bytes,
                        headers={"Content-Type": "image/jpeg"},
                    )
                except httpx.HTTPError as exc:
                    if frame_count % 10 == 0:
                        print(f"[mock_streamer] Waiting for backend /api/vision/frame: {exc}")

                if changed_slots:
                    try:
                        resp = client.post(
                            f"{api_base}/api/slots/update",
                            json={"zone_id": zone_id, "slots": changed_slots},
                        )
                        if resp.status_code == 200:
                            summary = ", ".join(
                                f"{s['slot_id']}->{str(s['status']).upper()}"
                                for s in changed_slots
                            )
                            print(f"[mock_streamer] Live flip pushed: {summary}")
                        else:
                            print(f"[mock_streamer] /api/slots/update HTTP {resp.status_code}: {resp.text}")
                    except httpx.HTTPError as exc:
                        print(f"[mock_streamer] /api/slots/update push skipped: {exc}")

                if show_window:
                    cv2.imshow("ParkPulse BLR - Mock Curbside Streamer", frame)
                    if (cv2.waitKey(1) & 0xFF) in (ord("q"), 27):
                        break

                frame_count += 1
                elapsed = time.monotonic() - tick_start
                sleep_for = max(0.0, frame_delay - elapsed)
                if sleep_for > 0:
                    time.sleep(sleep_for)
    except KeyboardInterrupt:
        print("\n[mock_streamer] Stopped cleanly (0 frames saved to disk).")
    finally:
        if show_window:
            cv2.destroyAllWindows()


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for the synthetic curbside streamer."""
    parser = argparse.ArgumentParser(
        description="Zero-video synthetic Bengaluru curbside parking streamer (640x360 RAM-only)."
    )
    parser.add_argument(
        "--api-url",
        default="http://127.0.0.1:8000",
        help="FastAPI backend base URL (default: http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--zone",
        default="indiranagar-12th-main",
        help="Target Bengaluru zone_id (default: indiranagar-12th-main).",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=5.0,
        help="Animation frame rate pushed to /api/vision/frame (default: 5.0).",
    )
    parser.add_argument(
        "--flip-interval",
        type=float,
        default=3.0,
        help="Seconds between vehicle enter/leave events (default: 3.0).",
    )
    parser.add_argument(
        "--sample-interval",
        type=float,
        default=15.0,
        help="Edge sampling cadence displayed on HUD & /api/vision/status (default: 15.0).",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Set reported HUD/status sample interval to 2.0s.",
    )
    parser.add_argument(
        "--iou-threshold",
        type=float,
        default=0.25,
        help="Minimum polygon overlap ratio (default: 0.25).",
    )
    parser.add_argument(
        "--polygons",
        default=str(DEFAULT_POLYGONS_PATH),
        help="Path to normalized slot_polygons.json.",
    )
    parser.add_argument(
        "--show-window",
        action="store_true",
        help="Preview synthetic stream in a local OpenCV window.",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=0,
        help="Optional frame cap before exit (0 = continuous).",
    )
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()
    effective_sample = 2.0 if args.demo else float(args.sample_interval)
    run_mock_streamer(
        api_url=args.api_url,
        zone_id=args.zone,
        fps=float(args.fps),
        flip_interval=float(args.flip_interval),
        sample_interval=effective_sample,
        iou_threshold=float(args.iou_threshold),
        polygons_path=Path(args.polygons),
        show_window=bool(args.show_window),
        max_frames=int(args.max_frames),
    )


if __name__ == "__main__":
    main()

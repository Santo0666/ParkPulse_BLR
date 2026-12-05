"""Zero-storage fixed-CCTV YOLOv8-nano parking detector (15s prod / 2s demo).

Strict Privacy-by-Design contract:
- Processes live/looped frames purely in RAM (never writes frames, faces, or plates to disk).
- Never accesses recorded shopkeeper DVR archives.
- Emits only anonymous JSON state payloads (~200B) and single RAM MJPEG frames (width=640, q=70).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time
from typing import Optional

import cv2
import httpx
import numpy as np
from ultralytics import YOLO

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

# COCO vehicle classes: car, motorcycle, bus, truck
VEHICLE_CLASSES: dict[int, str] = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}

# Expanded COCO classes for live stage tabletop webcam proof
TABLETOP_CLASSES: dict[int, str] = {
    **VEHICLE_CLASSES,
    39: "bottle",
    41: "cup",
    64: "mouse",
    65: "remote",
    67: "cell phone",
    73: "book",
}

DEFAULT_MODEL_PATH = PROJECT_ROOT / "yolov8n.pt"


def _format_interval_label(interval_sec: float) -> str:
    """Format sample interval cleanly for the top privacy HUD."""
    if float(interval_sec).is_integer():
        return f"{int(interval_sec)}s"
    return f"{interval_sec:.1f}s"


def _resize_to_width(frame: np.ndarray, target_width: int = 640) -> np.ndarray:
    """Resize BGR frame in RAM to target_width while preserving aspect ratio."""
    h, w = frame.shape[:2]
    if w == target_width or w <= 0:
        return frame
    new_h = max(1, int(round(h * (float(target_width) / float(w)))))
    return cv2.resize(frame, (target_width, new_h), interpolation=cv2.INTER_AREA)


def _encode_jpeg_ram(frame: np.ndarray, quality: int = 70) -> bytes:
    """Encode frame to JPEG bytes purely in RAM (never writes to disk)."""
    resized = _resize_to_width(frame, target_width=640)
    ok, encoded = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    if not ok:
        raise RuntimeError("Failed to encode frame to JPEG in RAM")
    return encoded.tobytes()


def _draw_annotations(
    frame: np.ndarray,
    polygons_px: dict[str, np.ndarray],
    slot_states: dict[str, dict[str, object]],
    detections: list[tuple[list[float], str, float]],
    sample_interval: float,
    tabletop_mode: bool = False,
    fps: float = 0.0,
) -> np.ndarray:
    """Draw translucent FREE/OCCUPIED slot polygons, boxes, and privacy HUD in RAM."""
    annotated = frame.copy()
    overlay = frame.copy()
    h, w = annotated.shape[:2]

    # Translucent Green (FREE) / Red (OCCUPIED) slot fills
    for slot_id, pts in polygons_px.items():
        state = slot_states.get(slot_id, {})
        is_occupied = state.get("status") == "occupied"
        # Emerald #10B981 -> BGR (129, 185, 16); Red #EF4444 -> BGR (68, 68, 239)
        color = (68, 68, 239) if is_occupied else (129, 185, 16)
        cv2.fillPoly(overlay, [pts], color)

    cv2.addWeighted(overlay, 0.30, annotated, 0.70, 0, annotated)

    # Crisp borders and labels
    for slot_id, pts in polygons_px.items():
        state = slot_states.get(slot_id, {})
        is_occupied = state.get("status") == "occupied"
        color = (68, 68, 239) if is_occupied else (129, 185, 16)
        label_status = "OCCUPIED" if is_occupied else "FREE"
        cv2.polylines(annotated, [pts], isClosed=True, color=color, thickness=2)

        x_min = int(np.min(pts[:, 0]))
        y_min = max(38, int(np.min(pts[:, 1])) + 18)
        cv2.rectangle(annotated, (x_min, y_min - 16), (x_min + 145, y_min + 4), (15, 23, 42), -1)
        cv2.putText(
            annotated,
            f"{slot_id} {label_status}",
            (x_min + 4, y_min - 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.40,
            color,
            1,
            cv2.LINE_AA,
        )

    # Vehicle bounding boxes (anonymous class + confidence only)
    for box_xyxy, label, conf in detections:
        x1, y1, x2, y2 = [int(round(v)) for v in box_xyxy]
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (245, 158, 11), 2)
        cv2.putText(
            annotated,
            f"{label} {conf:.2f}",
            (x1, max(36, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (245, 158, 11),
            1,
            cv2.LINE_AA,
        )

    # Top Edge Privacy HUD bar
    hud_h = max(28, int(round(h * 0.08)))
    cv2.rectangle(annotated, (0, 0), (w, hud_h), (42, 23, 15), -1)
    if tabletop_mode:
        fps_display = f"{fps:.1f} FPS" if fps > 0 else "LIVE FPS"
        hud_text = f"PARKPULSE LIVE WEBCAM PROOF | 0 FRAMES STORED | {fps_display}"
    else:
        interval_str = _format_interval_label(sample_interval)
        hud_text = f"PARKPULSE EDGE | {interval_str} SAMPLE | 0 FRAMES STORED"
    font_scale = max(0.38, min(0.62, w / 1200.0))
    (text_w, _), _ = cv2.getTextSize(hud_text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 2)
    if text_w > w - 20 and text_w > 0:
        font_scale = max(0.32, font_scale * float(w - 24) / float(text_w))
    cv2.putText(
        annotated,
        hud_text,
        (12, int(hud_h * 0.70)),
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        (129, 185, 16),
        2,
        cv2.LINE_AA,
    )
    return annotated


def _open_source(source: str) -> tuple[cv2.VideoCapture, bool]:
    """Open camera index or video file stream; returns (capture, is_camera)."""
    if source.isdigit():
        return cv2.VideoCapture(int(source)), True
    return cv2.VideoCapture(source), False


def _read_next_frame(cap: cv2.VideoCapture, is_camera: bool) -> Optional[np.ndarray]:
    """Read a live frame, seamlessly looping .mp4 files in RAM without disk writes."""
    ok, frame = cap.read()
    if ok and frame is not None:
        return frame
    if not is_camera:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
        if ok and frame is not None:
            return frame
    return None


def _advance_video_frames(cap: cv2.VideoCapture, interval_sec: float) -> None:
    """Skip intermediate frames in a video file to match the configured sample interval."""
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or fps > 120:
        fps = 25.0
    frames_to_skip = max(0, int(round(fps * interval_sec)) - 1)
    for _ in range(frames_to_skip):
        if not cap.grab():
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)


def _sleep_responsive(seconds: float, show_window: bool) -> bool:
    """Sleep in short slices so OpenCV GUI stays responsive. Returns False if quit requested."""
    deadline = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < deadline:
        if show_window:
            key = cv2.waitKey(50) & 0xFF
            if key in (ord("q"), 27):
                return False
        else:
            time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
    return True


def run_detector(
    source: str,
    zone_id: str,
    api_url: str,
    sample_interval: float,
    iou_threshold: float,
    show_window: bool,
    polygons_path: Path,
    model_path: Path,
    conf_threshold: float,
    max_samples: int = 0,
    tabletop_mode: bool = False,
    mirror: bool = False,
) -> None:
    """Run the zero-storage YOLOv8-nano edge detection loop purely in RAM."""
    os.environ.setdefault("YOLO_VERBOSE", "False")
    norm_polygons = load_slot_polygons(polygons_path, zone_id=zone_id)
    if not norm_polygons:
        raise RuntimeError(f"No slot polygons found in {polygons_path} for zone {zone_id!r}")

    print(f"[detector] Loading YOLOv8-nano from {model_path} (zero disk frame storage)...")
    model = YOLO(str(model_path))

    cap, is_camera = _open_source(source)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video/camera source: {source!r}")

    api_base = api_url.rstrip("/")
    initial_states: dict[str, str] = {}
    try:
        with httpx.Client(timeout=3.0) as init_client:
            resp = init_client.get(f"{api_base}/api/slots", params={"zone_id": zone_id})
            if resp.status_code == 200:
                for row in resp.json():
                    if row.get("slot_id") in norm_polygons and row.get("status") in ("free", "occupied"):
                        initial_states[row["slot_id"]] = row["status"]
    except httpx.HTTPError:
        pass

    stability = SlotStabilityBuffer(
        required_streak=3, default_status="free", initial_states=initial_states
    )
    active_classes = TABLETOP_CLASSES if tabletop_mode else VEHICLE_CLASSES
    target_classes = sorted(active_classes.keys())
    sample_count = 0
    smoothed_fps = 0.0
    prev_tick = time.monotonic()

    mode_label = "TABLETOP PROOF" if tabletop_mode else "EDGE CCTV"
    print(
        f"[detector] Streaming ({mode_label}) zone={zone_id} | sample_interval={sample_interval}s | "
        f"conf>={conf_threshold} | iou_threshold={iou_threshold} | mirror={mirror} | api={api_base}"
    )

    try:
        with httpx.Client(timeout=5.0) as client:
            while max_samples <= 0 or sample_count < max_samples:
                loop_start = time.monotonic()
                frame = _read_next_frame(cap, is_camera=is_camera)
                if frame is None:
                    print("[detector] Waiting for frame from source...")
                    if not _sleep_responsive(0.5, show_window):
                        break
                    continue

                if mirror:
                    frame = cv2.flip(frame, 1)

                polygons_px = {
                    slot_id: denormalize_polygon(pts, frame.shape)
                    for slot_id, pts in norm_polygons.items()
                }

                results = model.predict(
                    frame,
                    classes=target_classes,
                    conf=conf_threshold,
                    verbose=False,
                    save=False,
                )

                detections: list[tuple[list[float], str, float]] = []
                if results:
                    boxes = results[0].boxes
                    if boxes is not None and len(boxes) > 0:
                        xyxy_arr = boxes.xyxy.cpu().numpy()
                        cls_arr = boxes.cls.cpu().numpy().astype(int)
                        conf_arr = boxes.conf.cpu().numpy()
                        for xyxy, cls_id, conf_val in zip(xyxy_arr, cls_arr, conf_arr):
                            if float(conf_val) < conf_threshold:
                                continue
                            label = active_classes.get(int(cls_id))
                            if label is None:
                                continue
                            detections.append(([float(v) for v in xyxy], label, float(conf_val)))

                slot_states: dict[str, dict[str, object]] = {}
                changed_slots: list[dict[str, object]] = []

                for slot_id, poly_px in polygons_px.items():
                    best_ratio = 0.0
                    best_conf = 0.95
                    best_vehicle: Optional[str] = None
                    occupied_hit = False

                    for box_xyxy, vehicle_label, conf_val in detections:
                        ratio, centroid_inside = compute_slot_overlap(
                            box_xyxy, poly_px, frame.shape
                        )
                        if ratio >= iou_threshold or centroid_inside:
                            occupied_hit = True
                            if ratio >= best_ratio:
                                best_ratio = ratio
                                best_conf = conf_val
                                best_vehicle = vehicle_label

                    observed_status = "occupied" if occupied_hit else "free"
                    confirmed_status, did_flip = stability.update(slot_id, observed_status)

                    slot_item: dict[str, object] = {
                        "slot_id": slot_id,
                        "status": confirmed_status,
                        "confidence": round(float(best_conf if confirmed_status == "occupied" else 0.95), 3),
                        "vehicle_type": best_vehicle if confirmed_status == "occupied" else None,
                    }
                    slot_states[slot_id] = slot_item
                    if did_flip:
                        changed_slots.append(slot_item)

                now_tick = time.monotonic()
                inst_fps = 1.0 / max(1e-3, now_tick - prev_tick)
                prev_tick = now_tick
                smoothed_fps = inst_fps if smoothed_fps <= 0.0 else (0.7 * smoothed_fps + 0.3 * inst_fps)

                annotated = _draw_annotations(
                    frame=frame,
                    polygons_px=polygons_px,
                    slot_states=slot_states,
                    detections=detections,
                    sample_interval=sample_interval,
                    tabletop_mode=tabletop_mode,
                    fps=smoothed_fps,
                )

                jpeg_bytes = _encode_jpeg_ram(annotated, quality=70)
                try:
                    client.post(
                        f"{api_base}/api/vision/frame",
                        params={"interval_sec": sample_interval},
                        content=jpeg_bytes,
                        headers={"Content-Type": "image/jpeg"},
                    )
                except httpx.HTTPError as exc:
                    print(f"[detector] /api/vision/frame push skipped: {exc}")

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
                            print(f"[detector] Confirmed flip(s): {summary}")
                        else:
                            print(f"[detector] /api/slots/update HTTP {resp.status_code}: {resp.text}")
                    except httpx.HTTPError as exc:
                        print(f"[detector] /api/slots/update push skipped: {exc}")

                if show_window:
                    window_title = (
                        "ParkPulse BLR - Live Webcam Proof (RAM-Only)"
                        if tabletop_mode
                        else "ParkPulse BLR - Edge Detector (RAM-Only)"
                    )
                    cv2.imshow(window_title, annotated)
                    if (cv2.waitKey(1) & 0xFF) in (ord("q"), 27):
                        break

                sample_count += 1
                if max_samples > 0 and sample_count >= max_samples:
                    break

                elapsed = time.monotonic() - loop_start
                # In tabletop mode, run fast webcam cycles (~0.2s) so 3-frame flips occur in <2s
                cadence = min(0.2, sample_interval) if tabletop_mode else sample_interval
                remaining = max(0.0, cadence - elapsed)
                if not _sleep_responsive(remaining, show_window):
                    break

                if not is_camera and not tabletop_mode:
                    _advance_video_frames(cap, sample_interval)
    finally:
        cap.release()
        if show_window:
            cv2.destroyAllWindows()


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for the edge YOLOv8 parking detector."""
    parser = argparse.ArgumentParser(
        description="ParkPulse BLR Zero-Storage YOLOv8-nano Edge Detector."
    )
    parser.add_argument(
        "--source",
        default="0",
        help="Video file path (.mp4) or live camera index (default: 0).",
    )
    parser.add_argument(
        "--zone",
        default="indiranagar-12th-main",
        help="Target Bengaluru zone_id (default: indiranagar-12th-main).",
    )
    parser.add_argument(
        "--api-url",
        default="http://127.0.0.1:8000",
        help="FastAPI backend base URL (default: http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--sample-interval",
        type=float,
        default=None,
        help="Sampling interval in seconds (default: 15.0 prod, 2.0 --demo, 1.5 --tabletop-mode).",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Enable live stage demo mode (sets sample interval to 2.0 seconds).",
    )
    parser.add_argument(
        "--tabletop-mode",
        action="store_true",
        help="Enable live webcam tabletop proof mode (desk objects + vehicles, conf>=0.25, 1.5s default).",
    )
    parser.add_argument(
        "--mirror",
        action="store_true",
        help="Horizontally mirror camera frames (useful for front-facing webcams).",
    )
    parser.add_argument(
        "--iou-threshold",
        type=float,
        default=0.25,
        help="Minimum polygon overlap ratio to mark a slot occupied (default: 0.25).",
    )
    parser.add_argument(
        "--show-window",
        action="store_true",
        help="Display local OpenCV preview window.",
    )
    parser.add_argument(
        "--polygons",
        default=str(DEFAULT_POLYGONS_PATH),
        help="Path to normalized slot_polygons.json.",
    )
    parser.add_argument(
        "--model",
        default=str(DEFAULT_MODEL_PATH),
        help="Path to yolov8n.pt weights.",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=None,
        help="Minimum YOLO detection confidence (default: 0.30 standard, 0.25 --tabletop-mode).",
    )
    parser.add_argument(
        "--max-samples",
        type=int,
        default=0,
        help="Optional sample limit before exit (0 = continuous).",
    )
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()
    if args.sample_interval is not None:
        effective_interval = float(args.sample_interval)
    elif args.tabletop_mode:
        effective_interval = 1.5
    elif args.demo:
        effective_interval = 2.0
    else:
        effective_interval = 15.0

    if effective_interval <= 0:
        raise ValueError("--sample-interval must be > 0")

    effective_conf = (
        float(args.conf)
        if args.conf is not None
        else (0.25 if args.tabletop_mode else 0.30)
    )

    run_detector(
        source=args.source,
        zone_id=args.zone,
        api_url=args.api_url,
        sample_interval=effective_interval,
        iou_threshold=float(args.iou_threshold),
        show_window=bool(args.show_window),
        polygons_path=Path(args.polygons),
        model_path=Path(args.model),
        conf_threshold=effective_conf,
        max_samples=int(args.max_samples),
        tabletop_mode=bool(args.tabletop_mode),
        mirror=bool(args.mirror),
    )


if __name__ == "__main__":
    main()

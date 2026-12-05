"""30-second click-to-define normalized slot polygon calibration utility.

Usage:
    python vision/calibrate_slots.py --source <video.mp4_or_0>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Optional

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from vision.overlap import DEFAULT_POLYGONS_PATH, load_slot_polygons

ZONES_DATA_PATH = PROJECT_ROOT / "data" / "blr_zones.json"
DEFAULT_SLOTS = ["IND12-S1", "IND12-S2", "IND12-S3", "IND12-S4", "IND12-S5", "IND12-S6"]


def _resolve_slot_ids(zone_id: str, slots_arg: Optional[str]) -> list[str]:
    """Resolve ordered slot IDs from CLI override or data/blr_zones.json."""
    if slots_arg:
        parsed = [s.strip() for s in slots_arg.split(",") if s.strip()]
        if parsed:
            return parsed

    if ZONES_DATA_PATH.exists():
        data = json.loads(ZONES_DATA_PATH.read_text(encoding="utf-8"))
        for zone in data.get("zones", []):
            if zone.get("zone_id") == zone_id:
                ids = [s["slot_id"] for s in zone.get("slots", []) if "slot_id" in s]
                if ids:
                    return ids

    return list(DEFAULT_SLOTS)


def _open_capture_source(source: str) -> cv2.VideoCapture:
    """Open live camera index or video stream in RAM only."""
    if source.isdigit():
        return cv2.VideoCapture(int(source))
    return cv2.VideoCapture(source)


def _grab_reference_frame(source: str) -> np.ndarray:
    """Grab one live/initial frame into RAM without writing anything to disk."""
    cap = _open_capture_source(source)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video/camera source: {source!r}")
    try:
        # Warm up camera auto-exposure briefly if using a live webcam.
        warmup = 5 if source.isdigit() else 1
        frame: Optional[np.ndarray] = None
        for _ in range(warmup):
            ok, candidate = cap.read()
            if ok and candidate is not None:
                frame = candidate
        if frame is None:
            raise RuntimeError(f"Failed to read a frame from source: {source!r}")
        return frame
    finally:
        cap.release()


def _normalize_points(points_px: list[list[int]], frame_shape: tuple[int, ...]) -> list[list[float]]:
    """Convert pixel coordinates into clamped [0.0-1.0] normalized [x, y] pairs."""
    height, width = int(frame_shape[0]), int(frame_shape[1])
    normalized: list[list[float]] = []
    for px, py in points_px:
        nx = round(max(0.0, min(1.0, float(px) / float(width))), 4)
        ny = round(max(0.0, min(1.0, float(py) / float(height))), 4)
        normalized.append([nx, ny])
    return normalized


def _denormalize_for_preview(
    norm_points: list[list[float]], frame_shape: tuple[int, ...]
) -> np.ndarray:
    """Convert normalized points back to pixels solely for interactive UI preview."""
    height, width = int(frame_shape[0]), int(frame_shape[1])
    pts = [[int(round(p[0] * width)), int(round(p[1] * height))] for p in norm_points]
    return np.asarray(pts, dtype=np.int32)


def run_calibration(
    source: str,
    zone_id: str,
    output_path: Path,
    slot_ids: list[str],
) -> bool:
    """Launch interactive OpenCV 4-corner polygon calibration window.

    Returns True if saved, False if cancelled.
    """
    base_frame = _grab_reference_frame(source)
    existing_norm: dict[str, list[list[float]]] = {}
    if output_path.exists():
        try:
            existing_norm = load_slot_polygons(output_path, zone_id=zone_id)
        except Exception:
            existing_norm = {}

    completed: dict[str, list[list[int]]] = {}
    current_points: list[list[int]] = []
    slot_idx = 0

    window_name = "ParkPulse BLR - 30s Slot Polygon Calibrator"

    def on_mouse(event: int, x: int, y: int, _flags: int, _userdata: object) -> None:
        nonlocal slot_idx, current_points
        if event != cv2.EVENT_LBUTTONDOWN:
            return
        if slot_idx >= len(slot_ids):
            return
        current_points.append([int(x), int(y)])
        if len(current_points) == 4:
            completed[slot_ids[slot_idx]] = list(current_points)
            current_points = []
            slot_idx += 1

    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(window_name, on_mouse)

    saved = False
    try:
        while True:
            canvas = base_frame.copy()
            h, w = canvas.shape[:2]

            # Draw existing saved polygons lightly in gray for reference.
            for sid in slot_ids:
                if sid not in completed and sid in existing_norm:
                    pts = _denormalize_for_preview(existing_norm[sid], canvas.shape)
                    cv2.polylines(canvas, [pts], isClosed=True, color=(140, 140, 140), thickness=1)
                    cx, cy = pts.mean(axis=0).astype(int)
                    cv2.putText(
                        canvas,
                        f"{sid} (saved)",
                        (int(cx) - 35, int(cy)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.45,
                        (180, 180, 180),
                        1,
                        cv2.LINE_AA,
                    )

            # Draw newly calibrated polygons in bright emerald green.
            for sid, pts_px in completed.items():
                pts = np.asarray(pts_px, dtype=np.int32)
                overlay = canvas.copy()
                cv2.fillPoly(overlay, [pts], (129, 185, 16))
                cv2.addWeighted(overlay, 0.28, canvas, 0.72, 0, canvas)
                cv2.polylines(canvas, [pts], isClosed=True, color=(129, 185, 16), thickness=2)
                cx, cy = pts.mean(axis=0).astype(int)
                cv2.putText(
                    canvas,
                    sid,
                    (int(cx) - 28, int(cy)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (255, 255, 255),
                    2,
                    cv2.LINE_AA,
                )

            # Draw active in-progress clicks in amber.
            for idx_pt, (px, py) in enumerate(current_points):
                cv2.circle(canvas, (px, py), 5, (11, 158, 245), -1)
                if idx_pt > 0:
                    cv2.line(
                        canvas,
                        tuple(current_points[idx_pt - 1]),
                        (px, py),
                        (11, 158, 245),
                        2,
                    )

            # Top HUD banner (RAM-only).
            cv2.rectangle(canvas, (0, 0), (w, 56), (42, 23, 15), -1)
            if slot_idx < len(slot_ids):
                status_text = (
                    f"CALIBRATE [{zone_id}] | Slot {slot_idx + 1}/{len(slot_ids)}: "
                    f"{slot_ids[slot_idx]} ({len(current_points)}/4 corners)"
                )
            else:
                status_text = (
                    f"ALL {len(slot_ids)} SLOTS READY | Press 's' to save to {output_path.name}"
                )
            cv2.putText(
                canvas,
                status_text,
                (14, 22),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (129, 185, 16),
                2,
                cv2.LINE_AA,
            )
            cv2.putText(
                canvas,
                "Click 4 corners | [u] Undo | [n] Keep/Next | [r] Reset | [s] Save | [q] Quit",
                (14, 44),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (248, 250, 252),
                1,
                cv2.LINE_AA,
            )

            cv2.imshow(window_name, canvas)
            key = cv2.waitKey(20) & 0xFF

            if key in (ord("q"), 27):
                break
            if key in (ord("u"), ord("z")):
                if current_points:
                    current_points.pop()
                elif slot_idx > 0:
                    slot_idx -= 1
                    completed.pop(slot_ids[slot_idx], None)
            elif key == ord("r"):
                completed.clear()
                current_points.clear()
                slot_idx = 0
            elif key == ord("n") and slot_idx < len(slot_ids):
                current_points.clear()
                slot_idx += 1
            elif key == ord("s"):
                final_slots: dict[str, list[list[float]]] = {}
                for sid in slot_ids:
                    if sid in completed:
                        final_slots[sid] = _normalize_points(completed[sid], canvas.shape)
                    elif sid in existing_norm:
                        final_slots[sid] = existing_norm[sid]

                if not final_slots:
                    print("[calibrate] No polygons defined yet; define at least one slot before saving.")
                    continue

                payload = {"zone_id": zone_id, "slots": final_slots}
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                print(f"[calibrate] Saved {len(final_slots)} normalized slot polygons to {output_path}")
                saved = True
                break
    finally:
        cv2.destroyAllWindows()

    return saved


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for slot polygon calibration."""
    parser = argparse.ArgumentParser(
        description="30-second interactive 4-corner slot polygon calibrator (RAM-only)."
    )
    parser.add_argument(
        "--source",
        required=True,
        help="Video file path or camera index (e.g. 0).",
    )
    parser.add_argument(
        "--zone",
        default="indiranagar-12th-main",
        help="Target Bengaluru zone_id (default: indiranagar-12th-main).",
    )
    parser.add_argument(
        "--slots",
        default=None,
        help="Optional comma-separated slot IDs override (e.g. IND12-S1,IND12-S2).",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_POLYGONS_PATH),
        help="Output JSON path for normalized polygons.",
    )
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()
    slot_ids = _resolve_slot_ids(args.zone, args.slots)
    run_calibration(
        source=args.source,
        zone_id=args.zone,
        output_path=Path(args.output),
        slot_ids=slot_ids,
    )


if __name__ == "__main__":
    main()

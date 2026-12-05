"""Pure NumPy/OpenCV slot polygon overlap math and stability buffer (no shapely)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

import cv2
import numpy as np


DEFAULT_POLYGONS_PATH = Path(__file__).resolve().parent / "slot_polygons.json"


def compute_slot_overlap(
    box_xyxy: Sequence[float],
    polygon_px: Sequence[Sequence[float]] | np.ndarray,
    frame_shape: Sequence[int],
) -> tuple[float, bool]:
    """Compute intersection ratio over polygon area and whether box centroid is inside.

    Uses OpenCV ``cv2.fillPoly`` and bitwise intersection on uint8 masks (no ``shapely``).
    Returns ``(overlap_ratio, centroid_inside)``.
    """
    if len(frame_shape) < 2:
        raise ValueError(f"Expected frame_shape with at least 2 dims, got {frame_shape!r}")
    height, width = int(frame_shape[0]), int(frame_shape[1])
    if height <= 0 or width <= 0:
        return 0.0, False

    poly_pts = np.asarray(polygon_px, dtype=np.int32).reshape((-1, 2))
    if poly_pts.shape[0] < 3:
        return 0.0, False

    x1, y1, x2, y2 = (float(box_xyxy[0]), float(box_xyxy[1]), float(box_xyxy[2]), float(box_xyxy[3]))
    if x2 <= x1 or y2 <= y1:
        return 0.0, False

    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    centroid_inside = bool(cv2.pointPolygonTest(poly_pts, (cx, cy), False) >= 0)

    ix1 = max(0, min(width - 1, int(round(x1))))
    iy1 = max(0, min(height - 1, int(round(y1))))
    ix2 = max(0, min(width - 1, int(round(x2))))
    iy2 = max(0, min(height - 1, int(round(y2))))
    if x2 <= 0 or y2 <= 0 or x1 >= width or y1 >= height or ix2 < ix1 or iy2 < iy1:
        return 0.0, centroid_inside

    poly_mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(poly_mask, [poly_pts], 1)
    poly_area = int(cv2.countNonZero(poly_mask))
    if poly_area <= 0:
        return 0.0, centroid_inside

    box_mask = np.zeros((height, width), dtype=np.uint8)
    cv2.rectangle(box_mask, (ix1, iy1), (ix2, iy2), 1, thickness=-1)

    intersection_mask = cv2.bitwise_and(poly_mask, box_mask)
    intersection_area = int(cv2.countNonZero(intersection_mask))
    overlap_ratio = min(1.0, float(intersection_area) / float(poly_area))
    return overlap_ratio, centroid_inside


def denormalize_polygon(
    norm_points: Iterable[Sequence[float]],
    frame_shape: Sequence[int],
) -> np.ndarray:
    """Convert normalized [0.0-1.0] polygon vertices into pixel int32 (N, 2) array."""
    height, width = int(frame_shape[0]), int(frame_shape[1])
    pts: list[list[int]] = []
    for pt in norm_points:
        nx = max(0.0, min(1.0, float(pt[0])))
        ny = max(0.0, min(1.0, float(pt[1])))
        px = min(max(0, int(round(nx * width))), max(0, width - 1))
        py = min(max(0, int(round(ny * height))), max(0, height - 1))
        pts.append([px, py])
    return np.asarray(pts, dtype=np.int32)


def load_slot_polygons(
    json_path: str | Path = DEFAULT_POLYGONS_PATH,
    zone_id: Optional[str] = None,
) -> dict[str, list[list[float]]]:
    """Load normalized slot polygons from JSON.

    Supports ``{"zone_id": ..., "slots": {...}}``, ``{"zones": {...}}``, or flat
    ``{slot_id: [[x, y], ...]}``.
    """
    path = Path(json_path)
    raw: Any = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        if "zones" in raw and isinstance(raw["zones"], dict):
            if zone_id and zone_id in raw["zones"]:
                zone_entry = raw["zones"][zone_id]
                return dict(zone_entry.get("slots", zone_entry))
            first_zone = next(iter(raw["zones"].values()), {})
            return dict(first_zone.get("slots", first_zone))
        if "slots" in raw and isinstance(raw["slots"], dict):
            return {str(k): v for k, v in raw["slots"].items()}
        return {str(k): v for k, v in raw.items() if isinstance(v, list)}
    raise ValueError(f"Unsupported slot_polygons.json structure in {path}")


class SlotStabilityBuffer:
    """Debounce noisy single-frame occupancy flips with a consecutive streak check."""

    def __init__(
        self,
        required_streak: int = 3,
        default_status: str = "free",
        initial_states: Optional[dict[str, str]] = None,
    ) -> None:
        if required_streak < 1:
            raise ValueError("required_streak must be >= 1")
        if default_status not in ("free", "occupied"):
            raise ValueError("default_status must be 'free' or 'occupied'")

        self.required_streak = int(required_streak)
        self.default_status = default_status
        self._confirmed: dict[str, str] = dict(initial_states or {})
        self._pending_status: dict[str, str] = {}
        self._pending_streak: dict[str, int] = {}

    def get_state(self, slot_id: str) -> str:
        """Return the current confirmed status for ``slot_id``."""
        return self._confirmed.get(slot_id, self.default_status)

    def update(self, slot_id: str, observed_status: str) -> tuple[str, bool]:
        """Record an observed status for ``slot_id``.

        Returns ``(confirmed_status, did_flip)``. A state flip is confirmed only after
        ``required_streak`` consecutive observations of the new status.
        """
        if observed_status not in ("free", "occupied"):
            raise ValueError(f"Invalid status {observed_status!r}; expected 'free' or 'occupied'")

        current = self._confirmed.get(slot_id, self.default_status)
        if observed_status == current:
            self._pending_status.pop(slot_id, None)
            self._pending_streak.pop(slot_id, None)
            self._confirmed[slot_id] = current
            return current, False

        if self._pending_status.get(slot_id) == observed_status:
            streak = self._pending_streak.get(slot_id, 0) + 1
        else:
            streak = 1

        self._pending_status[slot_id] = observed_status
        self._pending_streak[slot_id] = streak

        if streak >= self.required_streak:
            self._confirmed[slot_id] = observed_status
            self._pending_status.pop(slot_id, None)
            self._pending_streak.pop(slot_id, None)
            return observed_status, True

        self._confirmed[slot_id] = current
        return current, False

    def reset(self, slot_id: Optional[str] = None) -> None:
        """Clear pending/confirmed tracking for one slot or all slots."""
        if slot_id is None:
            self._confirmed.clear()
            self._pending_status.clear()
            self._pending_streak.clear()
        else:
            self._confirmed.pop(slot_id, None)
            self._pending_status.pop(slot_id, None)
            self._pending_streak.pop(slot_id, None)

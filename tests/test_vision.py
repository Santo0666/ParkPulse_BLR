"""Unit tests for ParkPulse BLR vision overlap math and 3-frame stability buffer."""

from __future__ import annotations

import numpy as np
import pytest

from vision.overlap import (
    SlotStabilityBuffer,
    compute_slot_overlap,
    denormalize_polygon,
    load_slot_polygons,
)


def test_compute_slot_overlap_full_zero_and_partial() -> None:
    """Verify full overlap, zero overlap, partial overlap, and centroid checks."""
    frame_shape = (360, 640, 3)
    polygon = np.array([[100, 100], [200, 100], [200, 200], [100, 200]], dtype=np.int32)

    # Full coverage: box encloses entire 100x100 polygon
    full_ratio, full_centroid = compute_slot_overlap([90, 90, 210, 210], polygon, frame_shape)
    assert full_ratio == pytest.approx(1.0, abs=0.01)
    assert full_centroid is True

    # Zero coverage: box completely outside polygon
    zero_ratio, zero_centroid = compute_slot_overlap([300, 250, 420, 340], polygon, frame_shape)
    assert zero_ratio == 0.0
    assert zero_centroid is False

    # Half coverage: right half of polygon covered, centroid (175, 150) is inside
    half_ratio, half_centroid = compute_slot_overlap([150, 100, 200, 200], polygon, frame_shape)
    assert 0.45 <= half_ratio <= 0.55
    assert half_centroid is True

    # Small corner overlap: centroid outside polygon
    corner_ratio, corner_centroid = compute_slot_overlap([50, 50, 125, 125], polygon, frame_shape)
    assert 0.0 < corner_ratio < 0.15
    assert corner_centroid is False


def test_compute_slot_overlap_edge_cases() -> None:
    """Verify degenerate boxes, out-of-bounds boxes, and invalid frame_shape handling."""
    frame_shape = (360, 640)
    polygon = [[100, 100], [200, 100], [200, 200], [100, 200]]

    # Degenerate inverted box
    ratio, centroid = compute_slot_overlap([200, 200, 100, 100], polygon, frame_shape)
    assert ratio == 0.0
    assert centroid is False

    # Box completely off-screen
    off_ratio, off_centroid = compute_slot_overlap([700, 400, 800, 500], polygon, frame_shape)
    assert off_ratio == 0.0
    assert off_centroid is False

    # Fewer than 3 polygon points
    tiny_poly_ratio, tiny_poly_centroid = compute_slot_overlap([100, 100, 200, 200], [[10, 10], [20, 20]], frame_shape)
    assert tiny_poly_ratio == 0.0
    assert tiny_poly_centroid is False

    with pytest.raises(ValueError):
        compute_slot_overlap([10, 10, 50, 50], polygon, (360,))


def test_denormalize_and_load_slot_polygons() -> None:
    """Verify normalized polygons load cleanly for all 6 IND12 slots and scale to pixel coords."""
    polygons = load_slot_polygons()
    assert len(polygons) == 6
    assert "IND12-S1" in polygons

    pts_px = denormalize_polygon([[0.0, 0.0], [0.5, 0.5], [1.0, 1.0]], (360, 640))
    assert pts_px.shape == (3, 2)
    assert pts_px.dtype == np.int32
    assert pts_px[0].tolist() == [0, 0]
    assert pts_px[1].tolist() == [320, 180]
    assert pts_px[2].tolist() == [639, 359]


def test_slot_stability_buffer_requires_three_consecutive_frames() -> None:
    """SlotStabilityBuffer(required_streak=3) debounces 1-2 frame noise and confirms on frame 3."""
    buf = SlotStabilityBuffer(required_streak=3, default_status="free")
    assert buf.get_state("IND12-S1") == "free"

    # Frame 1 & 2 occupied -> still 'free', no flip
    assert buf.update("IND12-S1", "occupied") == ("free", False)
    assert buf.update("IND12-S1", "occupied") == ("free", False)

    # Interleaved 'free' resets pending streak
    assert buf.update("IND12-S1", "free") == ("free", False)
    assert buf.update("IND12-S1", "occupied") == ("free", False)
    assert buf.update("IND12-S1", "occupied") == ("free", False)

    # Third consecutive 'occupied' confirms flip
    assert buf.update("IND12-S1", "occupied") == ("occupied", True)
    assert buf.get_state("IND12-S1") == "occupied"

    # Subsequent 'occupied' does not re-flip
    assert buf.update("IND12-S1", "occupied") == ("occupied", False)

    # Independent slot does not share streak with IND12-S1
    assert buf.update("IND12-S2", "occupied") == ("free", False)
    assert buf.get_state("IND12-S2") == "free"

    # Transitioning back to 'free' also requires 3 consecutive 'free' frames
    assert buf.update("IND12-S1", "free") == ("occupied", False)
    assert buf.update("IND12-S1", "free") == ("occupied", False)
    assert buf.update("IND12-S1", "free") == ("free", True)

    with pytest.raises(ValueError):
        buf.update("IND12-S1", "unknown")

    buf.reset("IND12-S1")
    assert buf.get_state("IND12-S1") == "free"

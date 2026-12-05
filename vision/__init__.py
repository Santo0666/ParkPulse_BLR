"""ParkPulse BLR edge computer vision package (RAM-only, zero disk storage)."""

from vision.overlap import (
    SlotStabilityBuffer,
    compute_slot_overlap,
    denormalize_polygon,
    load_slot_polygons,
)

__all__ = [
    "SlotStabilityBuffer",
    "compute_slot_overlap",
    "denormalize_polygon",
    "load_slot_polygons",
]

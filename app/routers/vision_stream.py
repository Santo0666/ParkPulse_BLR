"""RAM-only live MJPEG frame buffer and privacy telemetry endpoints."""

from __future__ import annotations

import asyncio
import os
from typing import AsyncGenerator, Optional

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.db import now_ist_iso
from app.schemas import VisionFrameUploadResponse, VisionStatusResponse

router = APIRouter(prefix="/api/vision", tags=["vision"])

MAX_FRAME_BYTES = 512 * 1024  # 512 KB strict RAM guard
JPEG_MAGIC_BYTES = b"\xff\xd8\xff"

latest_frame: Optional[bytes] = None
last_frame_at: Optional[str] = None
sample_interval_sec: float = float(os.getenv("PARKPULSE_SAMPLE_INTERVAL", "15.0"))
_placeholder_jpeg: Optional[bytes] = None


def _get_placeholder_jpeg() -> bytes:
    """Generate and cache a dark-navy OpenCV/NumPy placeholder JPEG in RAM only."""
    global _placeholder_jpeg
    if _placeholder_jpeg is None:
        # #0F172A in BGR is (42, 23, 15)
        canvas = np.full((360, 640, 3), (42, 23, 15), dtype=np.uint8)
        cv2.rectangle(canvas, (16, 16), (624, 344), (59, 41, 30), 2)
        cv2.putText(
            canvas,
            "PARKPULSE EDGE | 0 FRAMES STORED",
            (46, 155),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (129, 185, 16),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            canvas,
            "Awaiting live shopkeeper CCTV sample (RAM-only buffer)",
            (54, 200),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (248, 250, 252),
            1,
            cv2.LINE_AA,
        )
        ok, encoded = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if not ok:
            raise RuntimeError("Failed to encode placeholder JPEG frame")
        _placeholder_jpeg = encoded.tobytes()
    return _placeholder_jpeg


@router.post("/frame", response_model=VisionFrameUploadResponse)
async def upload_vision_frame(
    request: Request,
    interval_sec: Optional[float] = Query(default=None, gt=0.0, le=300.0),
) -> VisionFrameUploadResponse:
    """Accept raw JPEG bytes into a single overwriting RAM buffer (zero disk writes)."""
    global latest_frame, last_frame_at, sample_interval_sec
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_FRAME_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Frame payload exceeds 512 KB limit",
                )
        except ValueError:
            pass

    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Empty frame payload")
    if len(body) > MAX_FRAME_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Frame payload exceeds 512 KB limit",
        )
    if len(body) < 3 or not body.startswith(JPEG_MAGIC_BYTES):
        raise HTTPException(
            status_code=415,
            detail="Unsupported media type: valid JPEG magic bytes required",
        )

    latest_frame = bytes(body)
    last_frame_at = now_ist_iso()
    if interval_sec is not None:
        sample_interval_sec = float(interval_sec)

    return VisionFrameUploadResponse(
        status="ok",
        bytes_in_ram=len(latest_frame),
        disk_storage_bytes=0,
        last_frame_at=last_frame_at,
    )


async def _mjpeg_generator() -> AsyncGenerator[bytes, None]:
    """Yield multipart MJPEG frames directly from RAM."""
    try:
        while True:
            frame_bytes = latest_frame if latest_frame is not None else _get_placeholder_jpeg()
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
            )
            await asyncio.sleep(0.5)
    except asyncio.CancelledError:
        return


@router.get("/feed")
async def stream_vision_feed() -> StreamingResponse:
    """Serve live RAM-only MJPEG stream (multipart/x-mixed-replace)."""
    return StreamingResponse(
        _mjpeg_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@router.get("/status", response_model=VisionStatusResponse)
def get_vision_status() -> VisionStatusResponse:
    """Return DPDP privacy-by-design edge telemetry."""
    return VisionStatusResponse(
        status="ok",
        privacy_mode="edge_only_zero_disk_storage",
        sample_interval_sec=sample_interval_sec,
        disk_storage_bytes=0,
        dvr_archive_access=False,
        has_live_frame=latest_frame is not None,
        last_frame_at=last_frame_at,
    )

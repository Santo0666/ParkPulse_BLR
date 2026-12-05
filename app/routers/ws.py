"""WebSocket endpoint streaming live slot updates and metrics."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.db import enrich_slots_with_metadata, get_db, now_ist_iso
from app.services.metrics import compute_metrics
from app.services.ws_manager import ws_manager

router = APIRouter(tags=["ws"])


@router.websocket("/ws/slots")
async def websocket_slots(websocket: WebSocket) -> None:
    """Accept WebSocket client, send initial snapshot + metrics, and keep connection alive."""
    await ws_manager.connect(websocket)
    try:
        conn = get_db()
        try:
            rows = conn.execute(
                "SELECT * FROM slot_states ORDER BY zone_id, slot_id"
            ).fetchall()
            slots = enrich_slots_with_metadata([dict(r) for r in rows])
            metrics = compute_metrics(conn)
        finally:
            conn.close()

        await websocket.send_json(
            {
                "type": "slot_update",
                "zone_id": "all",
                "slots": slots,
                "metrics": metrics,
                "timestamp": now_ist_iso(),
            }
        )

        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)

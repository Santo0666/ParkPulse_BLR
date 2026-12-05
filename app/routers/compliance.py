"""BTP compliance check and active parking session REST endpoints."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from app.db import get_db
from app.schemas import (
    ComplianceCheckResponse,
    DeleteSessionResponse,
    ParkSessionRequest,
    ParkSessionResponse,
)
from app.services.btp_rules import check_btp_compliance

router = APIRouter(prefix="/api/compliance", tags=["compliance"])


@router.get("/check", response_model=ComplianceCheckResponse)
def compliance_check(
    zone_id: str = Query(..., min_length=1, max_length=64),
    side: Literal["left", "right"] = Query(...),
    sim_date: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    sim_time: Optional[str] = Query(default=None, pattern=r"^\d{2}:\d{2}$"),
) -> ComplianceCheckResponse:
    """Check BTP odd/even and peak-hour parking legality for a zone and road side."""
    try:
        verdict = check_btp_compliance(
            zone_id=zone_id,
            side=side,
            sim_date=sim_date,
            sim_time=sim_time,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ComplianceCheckResponse(**verdict)


@router.post("/park", response_model=ParkSessionResponse)
def start_parking_session(payload: ParkSessionRequest) -> ParkSessionResponse:
    """Start an active parking compliance timer session in SQLite."""
    try:
        verdict = check_btp_compliance(
            zone_id=payload.zone_id,
            side=payload.side,
            sim_date=payload.sim_date,
            sim_time=payload.sim_time,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    conn = get_db()
    try:
        slot = conn.execute(
            "SELECT slot_id, side FROM slot_states WHERE slot_id = ? AND zone_id = ?",
            (payload.slot_id, payload.zone_id),
        ).fetchone()
        if slot is None:
            raise HTTPException(
                status_code=404,
                detail=f"Slot '{payload.slot_id}' not found in zone '{payload.zone_id}'",
            )

        cursor = conn.execute(
            """
            INSERT INTO parking_sessions (
                zone_id, slot_id, side, parked_at, cutoff_at, rule_summary, is_active
            ) VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (
                payload.zone_id,
                payload.slot_id,
                payload.side,
                verdict["evaluated_at"],
                verdict["cutoff_at"],
                verdict["rule_summary"],
            ),
        )
        conn.commit()
        session_id = int(cursor.lastrowid)

        row = conn.execute(
            "SELECT * FROM parking_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        return ParkSessionResponse(
            id=int(row["id"]),
            zone_id=row["zone_id"],
            slot_id=row["slot_id"],
            side=row["side"],
            parked_at=row["parked_at"],
            cutoff_at=row["cutoff_at"],
            rule_summary=row["rule_summary"],
            is_active=bool(row["is_active"]),
            is_legal_now=verdict["is_legal_now"],
            warning_level=verdict["warning_level"],
            minutes_remaining=verdict["minutes_remaining"],
        )
    finally:
        conn.close()


@router.get("/sessions", response_model=list[ParkSessionResponse])
def list_active_sessions() -> list[ParkSessionResponse]:
    """Return all active parking compliance sessions."""
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM parking_sessions WHERE is_active = 1 ORDER BY id DESC"
        ).fetchall()
        return [
            ParkSessionResponse(
                id=int(r["id"]),
                zone_id=r["zone_id"],
                slot_id=r["slot_id"],
                side=r["side"],
                parked_at=r["parked_at"],
                cutoff_at=r["cutoff_at"],
                rule_summary=r["rule_summary"],
                is_active=bool(r["is_active"]),
            )
            for r in rows
        ]
    finally:
        conn.close()


@router.delete("/sessions/{session_id}", response_model=DeleteSessionResponse)
def end_parking_session(session_id: int) -> DeleteSessionResponse:
    """End an active parking compliance timer session ('I Left')."""
    conn = get_db()
    try:
        existing = conn.execute(
            "SELECT id, is_active FROM parking_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=404,
                detail=f"Parking session '{session_id}' not found",
            )

        conn.execute(
            "UPDATE parking_sessions SET is_active = 0 WHERE id = ?",
            (session_id,),
        )
        conn.commit()
        return DeleteSessionResponse(
            status="ok",
            session_id=session_id,
            is_active=False,
        )
    finally:
        conn.close()

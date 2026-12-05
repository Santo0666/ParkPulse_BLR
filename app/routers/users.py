"""Optional multi-vehicle user garage REST endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.db import get_db, now_ist_iso
from app.schemas import (
    UserProfileResponse,
    UserProfileUpsertRequest,
    UserVehicleResponse,
)

router = APIRouter(prefix="/api/users", tags=["users"])


def _fetch_profile_by_email(conn, email: str) -> UserProfileResponse | None:
    """Load a user profile and its vehicles by normalized email, or None."""
    profile = conn.execute(
        "SELECT id, email, phone, created_at FROM user_profiles WHERE email = ?",
        (email,),
    ).fetchone()
    if profile is None:
        return None

    vehicle_rows = conn.execute(
        """
        SELECT id, label, vehicle_type
        FROM user_vehicles
        WHERE profile_id = ?
        ORDER BY id ASC
        """,
        (profile["id"],),
    ).fetchall()

    return UserProfileResponse(
        id=int(profile["id"]),
        email=profile["email"],
        phone=profile["phone"],
        created_at=profile["created_at"],
        vehicles=[
            UserVehicleResponse(
                id=int(v["id"]),
                label=v["label"],
                vehicle_type=v["vehicle_type"],
            )
            for v in vehicle_rows
        ],
    )


@router.post("/profile", response_model=UserProfileResponse)
def upsert_user_profile(payload: UserProfileUpsertRequest) -> UserProfileResponse:
    """Create or update a user's optional multi-vehicle garage profile."""
    conn = get_db()
    try:
        existing = conn.execute(
            "SELECT id FROM user_profiles WHERE email = ?",
            (payload.email,),
        ).fetchone()

        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO user_profiles (email, phone, created_at)
                VALUES (?, ?, ?)
                """,
                (payload.email, payload.phone, now_ist_iso()),
            )
            profile_id = int(cursor.lastrowid)
        else:
            profile_id = int(existing["id"])
            conn.execute(
                "UPDATE user_profiles SET phone = ? WHERE id = ?",
                (payload.phone, profile_id),
            )
            conn.execute(
                "DELETE FROM user_vehicles WHERE profile_id = ?",
                (profile_id,),
            )

        if payload.vehicles:
            conn.executemany(
                """
                INSERT INTO user_vehicles (profile_id, label, vehicle_type)
                VALUES (?, ?, ?)
                """,
                [(profile_id, v.label, v.vehicle_type) for v in payload.vehicles],
            )

        conn.commit()
        profile = _fetch_profile_by_email(conn, payload.email)
        assert profile is not None
        return profile
    finally:
        conn.close()


@router.get("/profile/{email}", response_model=UserProfileResponse)
def get_user_profile(email: str) -> UserProfileResponse:
    """Fetch a saved user garage profile and its vehicles by email."""
    normalized = email.strip().lower()
    conn = get_db()
    try:
        profile = _fetch_profile_by_email(conn, normalized)
        if profile is None:
            raise HTTPException(
                status_code=404,
                detail=f"Garage profile for '{normalized}' not found",
            )
        return profile
    finally:
        conn.close()

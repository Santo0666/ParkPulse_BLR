"""FastAPI application entrypoint for ParkPulse BLR."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.db import init_db
from app.routers import compliance, search, users, vision_stream, ws, zones

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLite WAL database and seed zones on startup."""
    init_db()
    yield


app = FastAPI(
    title="ParkPulse BLR",
    description="Privacy-First Fixed-CCTV Curbside Parking & BTP Compliance Engine",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(zones.router)
app.include_router(search.router)
app.include_router(users.router)
app.include_router(compliance.router)
app.include_router(ws.router)
app.include_router(vision_stream.router)

if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")

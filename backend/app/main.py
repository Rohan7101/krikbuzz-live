"""FastAPI application entrypoint for Krikbuzz Live."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import configure_logging, get_settings
from app.db import SessionLocal, init_db
from app.redis_bus import bus
from app.routes import ask, auth, chat, matches, predictions
from app.schemas import HealthResponse
from app.simulator import seed_initial_data, simulator_loop
from app.ws import router as ws_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)

    init_db()
    with SessionLocal() as db:
        seed_initial_data(db)

    await bus.connect()

    stop_event = asyncio.Event()
    sim_task: Optional[asyncio.Task] = None
    if settings.enable_simulator:
        sim_task = asyncio.create_task(simulator_loop(stop_event))

    try:
        yield
    finally:
        stop_event.set()
        if sim_task is not None:
            sim_task.cancel()
            try:
                await sim_task
            except (asyncio.CancelledError, Exception):
                pass
        await bus.close()


settings = get_settings()
app = FastAPI(
    title="Krikbuzz Live API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/api/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    return HealthResponse(status="ok")


app.include_router(auth.router)
app.include_router(matches.router)
app.include_router(predictions.router)
app.include_router(chat.router)
app.include_router(ask.router)
app.include_router(ws_router)

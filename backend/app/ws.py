"""WebSocket handler with subscribe-before-query replay and seq deduplication."""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Ball
from app.redis_bus import bus
from app.simulator import ball_to_schema

logger = logging.getLogger(__name__)

router = APIRouter()


@router.websocket("/ws")
async def match_websocket(
    websocket: WebSocket,
    matchId: str = Query(..., min_length=1, max_length=64),
    since: int = Query(default=0, ge=0),
    token: Optional[str] = Query(default=None),  # optional; stream remains compatible without token
) -> None:
    _ = token  # reserved for optional authenticated personalization
    await websocket.accept()

    last_sent_seq = max(since, 0)

    try:
        # Step 1: Subscribe to live pub/sub BEFORE querying DB so no ball published
        # during the DB replay window can ever be lost.
        async with bus.subscribe(matchId) as queue:
            # Step 2: Replay missed balls strictly after `since`, ordered by `seq`.
            with SessionLocal() as db:
                missed_balls: List[Ball] = (
                    db.execute(
                        select(Ball)
                        .where(Ball.match_id == matchId, Ball.seq > since)
                        .order_by(Ball.seq.asc())
                    )
                    .scalars()
                    .all()
                )
                replay_payloads = [
                    {
                        "type": "ball",
                        "seq": b.seq,
                        "matchId": matchId,
                        "replayed": True,
                        "ball": ball_to_schema(b).model_dump(mode="json"),
                    }
                    for b in missed_balls
                ]

            for payload in replay_payloads:
                seq = int(payload["seq"])
                if seq <= last_sent_seq:
                    continue
                await websocket.send_json(payload)
                last_sent_seq = seq

            # Step 3: Drain buffered live events gathered during replay, deduplicating by seq.
            buffered_balls: List[dict] = []
            buffered_others: List[dict] = []
            while not queue.empty():
                item = queue.get_nowait()
                if item.get("type") == "ball" and isinstance(item.get("seq"), int):
                    buffered_balls.append(item)
                else:
                    buffered_others.append(item)

            buffered_balls.sort(key=lambda e: int(e["seq"]))
            for item in buffered_balls:
                seq = int(item["seq"])
                if seq <= last_sent_seq:
                    continue
                await websocket.send_json(item)
                last_sent_seq = seq

            for item in buffered_others:
                await websocket.send_json(item)

            # Step 4: Stream live events forever with strictly increasing seq guard for balls.
            while True:
                event = await queue.get()
                event_type = event.get("type")
                if event_type == "match_reset":
                    last_sent_seq = 0
                    await websocket.send_json(event)
                elif event_type == "ball":
                    seq = event.get("seq")
                    if not isinstance(seq, int) or seq <= last_sent_seq:
                        continue
                    await websocket.send_json(event)
                    last_sent_seq = seq
                else:
                    await websocket.send_json(event)

    except WebSocketDisconnect:
        logger.debug("WebSocket disconnected (matchId=%s, last_seq=%d)", matchId, last_sent_seq)
    except Exception as exc:
        logger.warning("WebSocket error (matchId=%s): %s", matchId, exc)
        try:
            await websocket.close()
        except Exception:
            pass

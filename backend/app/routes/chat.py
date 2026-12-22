"""Fan chat routes: history read + Redis sliding-window rate limit (429) and moderation (422)."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_service import moderate_chat_message
from app.auth import get_current_user
from app.config import get_settings
from app.db import get_db
from app.models import ChatMessage, Match, User
from app.redis_bus import bus
from app.schemas import ChatMessageOut, ChatRequest

router = APIRouter(prefix="/api/matches", tags=["chat"])


@router.get("/{match_id}/chat", response_model=List[ChatMessageOut])
def get_chat_history(
    match_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> List[ChatMessageOut]:
    match = db.execute(select(Match.id).where(Match.id == match_id)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    rows = (
        db.execute(
            select(ChatMessage)
            .where(ChatMessage.match_id == match_id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    rows.reverse()
    return [
        ChatMessageOut(
            id=msg.id,
            match_id=msg.match_id,
            user_id=msg.user_id,
            user_name=msg.user_name,
            text=msg.text,
            created_at=msg.created_at,
        )
        for msg in rows
    ]


@router.post(
    "/{match_id}/chat",
    response_model=ChatMessageOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_chat_message(
    match_id: str,
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatMessageOut:
    match = db.execute(select(Match.id).where(Match.id == match_id)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    settings = get_settings()
    rate_key = f"krikbuzz:chat_rl:{match_id}:{user.id}"
    allowed = await bus.check_rate_limit(
        key=rate_key,
        limit=settings.chat_rate_limit_max,
        window_seconds=settings.chat_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Rate limit exceeded: maximum {settings.chat_rate_limit_max} "
                f"messages per {settings.chat_rate_limit_window_seconds} seconds."
            ),
        )

    text = payload.text.strip()
    is_clean, reason = await moderate_chat_message(text)
    if not is_clean:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=reason,
        )

    msg = ChatMessage(
        match_id=match_id,
        user_id=user.id,
        user_name=user.name,
        text=text,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)

    out = ChatMessageOut(
        id=msg.id,
        match_id=msg.match_id,
        user_id=msg.user_id,
        user_name=msg.user_name,
        text=msg.text,
        created_at=msg.created_at,
    )

    await bus.publish(
        match_id,
        {
            "type": "chat",
            "matchId": match_id,
            "message": out.model_dump(mode="json"),
        },
    )

    return out

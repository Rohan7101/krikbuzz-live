"""Grounded AI Q&A route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_service import answer_match_question
from app.db import get_db
from app.models import Match
from app.schemas import AskRequest, AskResponse

router = APIRouter(prefix="/api/matches", tags=["ask"])


@router.post("/{match_id}/ask", response_model=AskResponse)
async def ask_match(
    match_id: str,
    payload: AskRequest,
    db: Session = Depends(get_db),
) -> AskResponse:
    match = db.execute(select(Match).where(Match.id == match_id)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    answer = await answer_match_question(db=db, match=match, question=payload.question.strip())
    return AskResponse(answer=answer)

"""Prediction and leaderboard routes (delegating business logic to prediction_service)."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.models import User
from app.prediction_service import (
    create_prediction,
    get_leaderboard,
    get_user_predictions,
)
from app.redis_bus import bus
from app.schemas import LeaderboardResponse, PredictionOut, PredictionRequest

router = APIRouter(prefix="/api/matches", tags=["predictions"])


@router.post(
    "/{match_id}/predictions",
    response_model=PredictionOut,
    status_code=status.HTTP_201_CREATED,
)
async def submit_prediction(
    match_id: str,
    payload: PredictionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PredictionOut:
    prediction = create_prediction(
        db=db,
        match_id=match_id,
        user_id=user.id,
        innings=payload.innings,
        over=payload.over,
        bucket=payload.bucket,
    )
    entries = get_leaderboard(db=db, match_id=match_id)
    await bus.publish(
        match_id,
        {
            "type": "leaderboard",
            "matchId": match_id,
            "leaderboard": [entry.model_dump(mode="json") for entry in entries],
        },
    )
    return PredictionOut.model_validate(prediction)


@router.get("/{match_id}/predictions", response_model=List[PredictionOut])
def fetch_my_predictions(
    match_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[PredictionOut]:
    preds = get_user_predictions(db=db, match_id=match_id, user_id=user.id)
    return [PredictionOut.model_validate(p) for p in preds]


@router.get("/{match_id}/leaderboard", response_model=LeaderboardResponse)
def fetch_leaderboard(
    match_id: str,
    db: Session = Depends(get_db),
) -> LeaderboardResponse:
    entries = get_leaderboard(db=db, match_id=match_id)
    return LeaderboardResponse(match_id=match_id, leaderboard=entries)

"""Business logic for over-run predictions, locking, atomic scoring, and leaderboard."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Tuple

from fastapi import HTTPException, status
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Ball, Match, Prediction, User
from app.schemas import LeaderboardEntry

BUCKET_ORDER: Tuple[str, ...] = ("0-5", "6-10", "11+")
BUCKET_INDEX = {name: idx for idx, name in enumerate(BUCKET_ORDER)}


def bucket_for_runs(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def points_for_prediction(predicted_bucket: str, actual_bucket: str) -> int:
    pred_idx = BUCKET_INDEX[predicted_bucket]
    act_idx = BUCKET_INDEX[actual_bucket]
    diff = abs(pred_idx - act_idx)
    if diff == 0:
        return 10
    if diff == 1:
        return 3
    return 0


def create_prediction(
    db: Session,
    match_id: str,
    user_id: int,
    innings: int,
    over: int,
    bucket: str,
) -> Prediction:
    if bucket not in BUCKET_INDEX:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid bucket. Must be one of: 0-5, 6-10, 11+.",
        )

    match = db.execute(select(Match).where(Match.id == match_id)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    if over > match.overs_per_innings:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Over must be between 1 and {match.overs_per_innings}.",
        )

    # Lock once the over starts (any ball recorded in that over or a later over in the same innings).
    started_ball = db.execute(
        select(Ball.id)
        .where(
            Ball.match_id == match_id,
            Ball.innings == innings,
            Ball.over >= over,
        )
        .limit(1)
    ).scalar_one_or_none()

    if started_ball is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Predictions are locked for innings {innings}, over {over}.",
        )

    existing = db.execute(
        select(Prediction.id).where(
            Prediction.match_id == match_id,
            Prediction.user_id == user_id,
            Prediction.innings == innings,
            Prediction.over == over,
        )
    ).scalar_one_or_none()

    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already submitted a prediction for this over.",
        )

    prediction = Prediction(
        match_id=match_id,
        user_id=user_id,
        innings=innings,
        over=over,
        bucket=bucket,
    )
    db.add(prediction)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already submitted a prediction for this over.",
        ) from exc

    db.refresh(prediction)
    return prediction


def score_completed_over(
    db: Session,
    match_id: str,
    innings: int,
    over: int,
) -> int:
    """Atomically score all unscored predictions for a completed over.

    Uses `scored_at IS NULL` guard inside the transaction to prevent double-scoring
    across concurrent requests or multiple API instances.
    """
    actual_runs = db.execute(
        select(func.coalesce(func.sum(Ball.total_runs), 0)).where(
            Ball.match_id == match_id,
            Ball.innings == innings,
            Ball.over == over,
        )
    ).scalar_one()

    actual_runs_int = int(actual_runs)
    actual_bucket = bucket_for_runs(actual_runs_int)
    now = datetime.now(timezone.utc)

    stmt = select(Prediction).where(
        Prediction.match_id == match_id,
        Prediction.innings == innings,
        Prediction.over == over,
        Prediction.scored_at.is_(None),
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    pending = db.execute(stmt).scalars().all()

    scored_count = 0
    for pred in pending:
        pred.actual_runs = actual_runs_int
        pred.actual_bucket = actual_bucket
        pred.points = points_for_prediction(pred.bucket, actual_bucket)
        pred.scored_at = now
        scored_count += 1

    if scored_count > 0:
        db.commit()

    return scored_count


def get_user_predictions(
    db: Session,
    match_id: str,
    user_id: int,
) -> List[Prediction]:
    match = db.execute(select(Match.id).where(Match.id == match_id)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    return (
        db.execute(
            select(Prediction)
            .where(Prediction.match_id == match_id, Prediction.user_id == user_id)
            .order_by(Prediction.innings.asc(), Prediction.over.asc())
        )
        .scalars()
        .all()
    )


def get_leaderboard(db: Session, match_id: str) -> List[LeaderboardEntry]:
    match = db.execute(select(Match.id).where(Match.id == match_id)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    rows = db.execute(
        select(
            User.id.label("user_id"),
            User.name.label("name"),
            func.coalesce(func.sum(Prediction.points), 0).label("points"),
            func.count(Prediction.id).label("predictions_count"),
            func.coalesce(
                func.sum(case((Prediction.points == 10, 1), else_=0)),
                0,
            ).label("exact_hits"),
        )
        .join(Prediction, Prediction.user_id == User.id)
        .where(Prediction.match_id == match_id)
        .group_by(User.id, User.name)
        .order_by(
            func.coalesce(func.sum(Prediction.points), 0).desc(),
            func.coalesce(
                func.sum(case((Prediction.points == 10, 1), else_=0)),
                0,
            ).desc(),
            User.name.asc(),
        )
    ).all()

    entries: List[LeaderboardEntry] = []
    for rank, row in enumerate(rows, start=1):
        entries.append(
            LeaderboardEntry(
                rank=rank,
                user_id=int(row.user_id),
                name=str(row.name),
                points=int(row.points),
                predictions_count=int(row.predictions_count),
                exact_hits=int(row.exact_hits),
            )
        )
    return entries

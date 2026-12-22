"""Match routes: list matches, balls replay, and admin simulate trigger."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.ai_service import compute_run_rate, format_overs
from app.auth import require_role
from app.db import get_db
from app.models import Ball, InningsSummary, Match, User
from app.schemas import (
    BallOut,
    BallsResponse,
    InningsScoreOut,
    InningsSummaryOut,
    MatchOut,
    ScoreSnapshot,
)
from app.simulator import advance_match_one_ball, ball_to_schema

router = APIRouter(prefix="/api/matches", tags=["matches"])


def _build_match_out(db: Session, match: Match) -> MatchOut:
    innings_rows = db.execute(
        select(
            Ball.innings,
            func.coalesce(func.sum(Ball.total_runs), 0).label("runs"),
            func.coalesce(func.sum(case((Ball.is_wicket.is_(True), 1), else_=0)), 0).label("wickets"),
            func.coalesce(func.sum(case((Ball.is_legal.is_(True), 1), else_=0)), 0).label("legal_balls"),
        )
        .where(Ball.match_id == match.id)
        .group_by(Ball.innings)
        .order_by(Ball.innings.asc())
    ).all()

    innings_scores: List[InningsScoreOut] = []
    current_score = ScoreSnapshot(runs=0, wickets=0, legal_balls=0, overs="0.0", run_rate=0.0)
    current_over = 1

    for row in innings_rows:
        inn_num = int(row.innings)
        runs = int(row.runs)
        wickets = int(row.wickets)
        legal_balls = int(row.legal_balls)
        overs = format_overs(legal_balls)
        rr = compute_run_rate(runs, legal_balls)
        innings_scores.append(
            InningsScoreOut(
                innings=inn_num,
                batting_team=match.team_a if inn_num == 1 else match.team_b,
                runs=runs,
                wickets=wickets,
                legal_balls=legal_balls,
                overs=overs,
                run_rate=rr,
            )
        )
        if inn_num == match.current_innings:
            current_score = ScoreSnapshot(
                runs=runs,
                wickets=wickets,
                legal_balls=legal_balls,
                overs=overs,
                run_rate=rr,
            )
            current_over = min((legal_balls // 6) + 1, match.overs_per_innings)

    summaries = db.execute(
        select(InningsSummary)
        .where(InningsSummary.match_id == match.id)
        .order_by(InningsSummary.innings.asc())
    ).scalars().all()

    return MatchOut(
        id=match.id,
        title=match.title,
        team_a=match.team_a,
        team_b=match.team_b,
        venue=match.venue,
        overs_per_innings=match.overs_per_innings,
        status=match.status,
        current_innings=match.current_innings,
        current_over=current_over,
        batting_team=match.batting_team,
        bowling_team=match.bowling_team,
        last_seq=match.last_seq,
        target=match.target,
        result_text=match.result_text,
        score=current_score,
        innings_scores=innings_scores,
        summaries=[
            InningsSummaryOut(
                innings=s.innings,
                summary=s.summary,
                highlights=list(s.highlights or []),
                created_at=s.created_at,
            )
            for s in summaries
        ],
    )


@router.get("", response_model=List[MatchOut])
def list_matches(db: Session = Depends(get_db)) -> List[MatchOut]:
    matches = db.execute(select(Match).order_by(Match.id.asc())).scalars().all()
    return [_build_match_out(db, m) for m in matches]


@router.get("/{match_id}/balls", response_model=BallsResponse)
def get_match_balls(
    match_id: str,
    since: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> BallsResponse:
    match = db.execute(select(Match.id).where(Match.id == match_id)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )

    balls = (
        db.execute(
            select(Ball)
            .where(Ball.match_id == match_id, Ball.seq > since)
            .order_by(Ball.seq.asc())
        )
        .scalars()
        .all()
    )
    return BallsResponse(balls=[ball_to_schema(b) for b in balls])


@router.post("/{match_id}/simulate", response_model=BallOut)
async def simulate_ball(
    match_id: str,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> BallOut:
    ball_out = await advance_match_one_ball(db, match_id)
    if ball_out is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
    return ball_out

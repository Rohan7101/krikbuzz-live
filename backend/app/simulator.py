"""Asyncio live ball simulator and match seeding logic."""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.ai_service import (
    compute_run_rate,
    format_overs,
    generate_ball_commentary,
    generate_innings_summary,
)
from app.auth import hash_password
from app.config import get_settings
from app.db import SessionLocal
from app.models import Ball, InningsSummary, Match, Prediction, User
from app.prediction_service import get_leaderboard, score_completed_over
from app.redis_bus import bus
from app.schemas import BallOut, ScoreSnapshot

logger = logging.getLogger(__name__)

TEAM_A_BATTERS = [
    "R. Sharma",
    "V. Kohli",
    "S. Yadav",
    "H. Pandya",
    "R. Jadeja",
    "K. Rahul",
    "S. Gill",
]
TEAM_B_BATTERS = [
    "T. Head",
    "D. Warner",
    "M. Marsh",
    "G. Maxwell",
    "M. Stoinis",
    "J. Inglis",
    "P. Cummins",
]
TEAM_A_BOWLERS = ["J. Bumrah", "M. Shami", "M. Siraj", "K. Yadav", "H. Pandya"]
TEAM_B_BOWLERS = ["M. Starc", "P. Cummins", "J. Hazlewood", "A. Zampa", "G. Maxwell"]
WICKET_TYPES = ["bowled", "caught", "lbw", "caught behind", "run out"]

# Weighted realistic T20 ball outcomes
_OUTCOMES = [
    ("dot", 24),
    ("single", 28),
    ("double", 11),
    ("four", 14),
    ("six", 7),
    ("wide", 6),
    ("no_ball", 3),
    ("wicket", 7),
]
_OUTCOME_LABELS = [o[0] for o in _OUTCOMES]
_OUTCOME_WEIGHTS = [o[1] for o in _OUTCOMES]


def seed_initial_data(db: Session) -> None:
    """Ensure the demo match and optional seed users exist."""
    settings = get_settings()

    demo_id = settings.demo_match_id
    match = db.execute(select(Match).where(Match.id == demo_id)).scalar_one_or_none()
    if match is None:
        match = Match(
            id=demo_id,
            title="IND vs AUS — Live T20 Demo",
            team_a="India",
            team_b="Australia",
            venue="M. Chinnaswamy Stadium, Bengaluru",
            overs_per_innings=settings.demo_overs_per_innings,
            status="live",
            current_innings=1,
            batting_team="India",
            bowling_team="Australia",
            last_seq=0,
        )
        db.add(match)
        db.commit()
        logger.info("Seeded demo match id='%s'", demo_id)

    if settings.seed_admin_email and settings.seed_admin_password:
        existing_admin = db.execute(
            select(User).where(User.email == settings.seed_admin_email.lower())
        ).scalar_one_or_none()
        if existing_admin is None:
            db.add(
                User(
                    email=settings.seed_admin_email.lower(),
                    name=settings.seed_admin_name,
                    password_hash=hash_password(settings.seed_admin_password),
                    role="admin",
                )
            )
            db.commit()
            logger.info("Seeded admin user.")

    if settings.seed_fan_email and settings.seed_fan_password:
        existing_fan = db.execute(
            select(User).where(User.email == settings.seed_fan_email.lower())
        ).scalar_one_or_none()
        if existing_fan is None:
            db.add(
                User(
                    email=settings.seed_fan_email.lower(),
                    name=settings.seed_fan_name,
                    password_hash=hash_password(settings.seed_fan_password),
                    role="fan",
                )
            )
            db.commit()
            logger.info("Seeded demo fan user.")


def ball_to_schema(ball: Ball) -> BallOut:
    return BallOut(
        id=ball.id,
        match_id=ball.match_id,
        seq=ball.seq,
        innings=ball.innings,
        over=ball.over,
        ball_in_over=ball.ball_in_over,
        is_legal=ball.is_legal,
        runs_batter=ball.runs_batter,
        runs_extras=ball.runs_extras,
        extra_type=ball.extra_type,
        total_runs=ball.total_runs,
        is_wicket=ball.is_wicket,
        wicket_type=ball.wicket_type,
        batter=ball.batter,
        bowler=ball.bowler,
        commentary=ball.commentary,
        score_snapshot=ScoreSnapshot(
            runs=ball.innings_runs,
            wickets=ball.innings_wickets,
            legal_balls=ball.innings_legal_balls,
            overs=format_overs(ball.innings_legal_balls),
            run_rate=compute_run_rate(ball.innings_runs, ball.innings_legal_balls),
        ),
        created_at=ball.created_at,
    )


def _pick_outcome(rng: random.Random) -> str:
    return rng.choices(_OUTCOME_LABELS, weights=_OUTCOME_WEIGHTS, k=1)[0]


def _is_postgres(db: Session) -> bool:
    return db.bind is not None and db.bind.dialect.name == "postgresql"


async def advance_match_one_ball(
    db: Session,
    match_id: str,
    rng: Optional[random.Random] = None,
) -> Optional[BallOut]:
    """Advance match by one delivery, persist, score completed over, and publish."""
    if rng is None:
        rng = random.Random()

    stmt = select(Match).where(Match.id == match_id)
    if _is_postgres(db):
        stmt = stmt.with_for_update()

    match = db.execute(stmt).scalar_one_or_none()
    if match is None:
        return None

    # If previous match completed, loop seamlessly by resetting the demo match.
    if match.status == "completed":
        _reset_demo_match(db, match)
        await bus.publish(match_id, {"type": "match_reset", "matchId": match_id})
        await bus.publish(
            match_id,
            {"type": "leaderboard", "matchId": match_id, "leaderboard": []},
        )
        stmt = select(Match).where(Match.id == match_id)
        if _is_postgres(db):
            stmt = stmt.with_for_update()
        match = db.execute(stmt).scalar_one()

    innings = match.current_innings

    agg = db.execute(
        select(
            func.coalesce(func.sum(Ball.total_runs), 0),
            func.coalesce(func.sum(case((Ball.is_wicket.is_(True), 1), else_=0)), 0),
            func.coalesce(func.sum(case((Ball.is_legal.is_(True), 1), else_=0)), 0),
        ).where(Ball.match_id == match_id, Ball.innings == innings)
    ).one()

    cur_runs, cur_wickets, cur_legal_balls = int(agg[0]), int(agg[1]), int(agg[2])

    current_over = (cur_legal_balls // 6) + 1
    legal_in_over = cur_legal_balls % 6

    batters = TEAM_A_BATTERS if innings == 1 else TEAM_B_BATTERS
    bowlers = TEAM_B_BOWLERS if innings == 1 else TEAM_A_BOWLERS
    batter = batters[min(cur_wickets, len(batters) - 1)]
    bowler = bowlers[(current_over - 1) % len(bowlers)]

    outcome = _pick_outcome(rng)

    runs_batter = 0
    runs_extras = 0
    extra_type: Optional[str] = None
    is_legal = True
    is_wicket = False
    wicket_type: Optional[str] = None

    if outcome == "dot":
        runs_batter = 0
    elif outcome == "single":
        runs_batter = 1
    elif outcome == "double":
        runs_batter = 2
    elif outcome == "four":
        runs_batter = 4
    elif outcome == "six":
        runs_batter = 6
    elif outcome == "wide":
        is_legal = False
        extra_type = "wide"
        runs_extras = 1
    elif outcome == "no_ball":
        is_legal = False
        extra_type = "no_ball"
        runs_extras = 1
        runs_batter = rng.choice([0, 1, 2, 4])
    elif outcome == "wicket":
        is_wicket = True
        wicket_type = rng.choice(WICKET_TYPES)

    total_runs = runs_batter + runs_extras
    new_runs = cur_runs + total_runs
    new_wickets = cur_wickets + (1 if is_wicket else 0)
    new_legal_balls = cur_legal_balls + (1 if is_legal else 0)

    # For extras, ball_in_over stays at the next legal ball index (never advances legal count)
    ball_in_over = legal_in_over + 1 if is_legal else max(legal_in_over, 1)

    next_seq = match.last_seq + 1
    commentary = generate_ball_commentary(
        batter=batter,
        bowler=bowler,
        runs_batter=runs_batter,
        runs_extras=runs_extras,
        extra_type=extra_type,
        total_runs=total_runs,
        is_wicket=is_wicket,
        wicket_type=wicket_type,
        innings_runs=new_runs,
        innings_wickets=new_wickets,
        seq=next_seq,
    )

    ball = Ball(
        match_id=match_id,
        seq=next_seq,
        innings=innings,
        over=current_over,
        ball_in_over=ball_in_over,
        is_legal=is_legal,
        runs_batter=runs_batter,
        runs_extras=runs_extras,
        extra_type=extra_type,
        total_runs=total_runs,
        is_wicket=is_wicket,
        wicket_type=wicket_type,
        batter=batter,
        bowler=bowler,
        commentary=commentary,
        innings_runs=new_runs,
        innings_wickets=new_wickets,
        innings_legal_balls=new_legal_balls,
    )
    match.last_seq = next_seq
    db.add(ball)
    db.commit()
    db.refresh(ball)

    ball_out = ball_to_schema(ball)

    # Publish ball immediately to Redis / local subscribers for <1s fan-out
    event_payload = {
        "type": "ball",
        "seq": ball_out.seq,
        "matchId": match_id,
        "ball": ball_out.model_dump(mode="json"),
    }
    await bus.publish(match_id, event_payload)

    # Detect over end (6 legal balls completed)
    over_ended = is_legal and (new_legal_balls % 6 == 0)
    max_legal_balls = match.overs_per_innings * 6
    target_chased = innings == 2 and match.target is not None and new_runs >= match.target
    innings_ended = (new_wickets >= 10) or (new_legal_balls >= max_legal_balls) or target_chased

    if over_ended or innings_ended:
        scored = score_completed_over(db, match_id, innings, current_over)
        if scored > 0:
            lb = get_leaderboard(db, match_id)
            await bus.publish(
                match_id,
                {
                    "type": "leaderboard",
                    "matchId": match_id,
                    "leaderboard": [entry.model_dump(mode="json") for entry in lb],
                },
            )

    if innings_ended:
        summary_text, highlights = await generate_innings_summary(db, match, innings)
        existing_summary = db.execute(
            select(InningsSummary).where(
                InningsSummary.match_id == match_id,
                InningsSummary.innings == innings,
            )
        ).scalar_one_or_none()
        if existing_summary is None:
            summary_row = InningsSummary(
                match_id=match_id,
                innings=innings,
                summary=summary_text,
                highlights=highlights,
            )
            db.add(summary_row)
            db.commit()
            db.refresh(summary_row)
            await bus.publish(
                match_id,
                {
                    "type": "summary",
                    "matchId": match_id,
                    "innings": innings,
                    "summary": summary_text,
                    "highlights": highlights,
                    "created_at": summary_row.created_at.isoformat(),
                },
            )

        if innings == 1:
            match.current_innings = 2
            match.batting_team = match.team_b
            match.bowling_team = match.team_a
            match.target = new_runs + 1
            db.commit()
        else:
            match.status = "completed"
            if match.target is not None and new_runs >= match.target:
                match.result_text = f"{match.team_b} won by {10 - new_wickets} wickets"
            elif match.target is not None and new_runs == match.target - 1:
                match.result_text = "Match tied"
            else:
                runs_margin = (match.target - 1 - new_runs) if match.target is not None else 0
                match.result_text = f"{match.team_a} won by {runs_margin} runs"
            db.commit()

    return ball_out


def _reset_demo_match(db: Session, match: Match) -> None:
    """Reset the demo match (including prior-cycle predictions) so it loops cleanly."""
    db.query(Ball).filter(Ball.match_id == match.id).delete()
    db.query(InningsSummary).filter(InningsSummary.match_id == match.id).delete()
    db.query(Prediction).filter(Prediction.match_id == match.id).delete()
    match.status = "live"
    match.current_innings = 1
    match.batting_team = match.team_a
    match.bowling_team = match.team_b
    match.last_seq = 0
    match.target = None
    match.result_text = None
    db.commit()
    logger.info("Looped and reset demo match '%s' (balls, summaries, predictions cleared).", match.id)


async def simulator_loop(stop_event: asyncio.Event) -> None:
    """Background asyncio task driving the demo match every ~2.5s."""
    settings = get_settings()
    lock_key = f"krikbuzz:sim_leader:{settings.demo_match_id}"
    interval = settings.simulator_interval_seconds
    logger.info("Simulator loop started (match='%s', interval=%.2fs)", settings.demo_match_id, interval)

    try:
        while not stop_event.is_set():
            try:
                is_leader = await bus.acquire_leader_lock(lock_key, ttl_seconds=max(15, int(interval * 5)))
                if is_leader:
                    with SessionLocal() as db:
                        await advance_match_one_ball(db, settings.demo_match_id)
            except Exception as exc:
                logger.exception("Simulator tick error: %s", exc)

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue
    finally:
        await bus.release_leader_lock(lock_key)
        logger.info("Simulator loop stopped.")

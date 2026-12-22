"""Pydantic schemas matching the exact Krikbuzz Live API contract."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

PredictionBucket = Literal["0-5", "6-10", "11+"]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    name: str = Field(min_length=1, max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: str


class AuthResponse(BaseModel):
    token: str
    user: UserOut


class ScoreSnapshot(BaseModel):
    runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float


class BallOut(BaseModel):
    id: int
    match_id: str
    seq: int
    innings: int
    over: int
    ball_in_over: int
    is_legal: bool
    runs_batter: int
    runs_extras: int
    extra_type: Optional[str] = None
    total_runs: int
    is_wicket: bool
    wicket_type: Optional[str] = None
    batter: str
    bowler: str
    commentary: str
    score_snapshot: ScoreSnapshot
    created_at: datetime


class BallsResponse(BaseModel):
    balls: List[BallOut]


class InningsSummaryOut(BaseModel):
    innings: int
    summary: str
    highlights: List[str]
    created_at: datetime


class InningsScoreOut(BaseModel):
    innings: int
    batting_team: str
    runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float


class MatchOut(BaseModel):
    id: str
    title: str
    team_a: str
    team_b: str
    venue: str
    overs_per_innings: int
    status: str
    current_innings: int
    current_over: int
    batting_team: str
    bowling_team: str
    last_seq: int
    target: Optional[int] = None
    result_text: Optional[str] = None
    score: ScoreSnapshot
    innings_scores: List[InningsScoreOut] = Field(default_factory=list)
    summaries: List[InningsSummaryOut] = Field(default_factory=list)


class PredictionRequest(BaseModel):
    innings: int = Field(ge=1, le=4)
    over: int = Field(ge=1, le=50)
    bucket: PredictionBucket


class PredictionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    match_id: str
    user_id: int
    innings: int
    over: int
    bucket: str
    actual_runs: Optional[int] = None
    actual_bucket: Optional[str] = None
    points: Optional[int] = None
    scored_at: Optional[datetime] = None
    created_at: datetime


class LeaderboardEntry(BaseModel):
    rank: int
    user_id: int
    name: str
    points: int
    predictions_count: int
    exact_hits: int


class LeaderboardResponse(BaseModel):
    match_id: str
    leaderboard: List[LeaderboardEntry]


class ChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class ChatMessageOut(BaseModel):
    id: int
    match_id: str
    user_id: int
    user_name: str
    text: str
    created_at: datetime


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=400)


class AskResponse(BaseModel):
    answer: str

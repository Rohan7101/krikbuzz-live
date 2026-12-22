"""SQLAlchemy 2.0 ORM models for Krikbuzz Live."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="fan")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    predictions: Mapped[List["Prediction"]] = relationship(back_populates="user")
    chat_messages: Mapped[List["ChatMessage"]] = relationship(back_populates="user")


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    team_a: Mapped[str] = mapped_column(String(100), nullable=False)
    team_b: Mapped[str] = mapped_column(String(100), nullable=False)
    venue: Mapped[str] = mapped_column(String(160), nullable=False, default="M. Chinnaswamy Stadium, Bengaluru")
    overs_per_innings: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="live")
    current_innings: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    batting_team: Mapped[str] = mapped_column(String(100), nullable=False)
    bowling_team: Mapped[str] = mapped_column(String(100), nullable=False)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    target: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    result_text: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    balls: Mapped[List["Ball"]] = relationship(back_populates="match", cascade="all, delete-orphan")
    predictions: Mapped[List["Prediction"]] = relationship(back_populates="match", cascade="all, delete-orphan")
    chat_messages: Mapped[List["ChatMessage"]] = relationship(back_populates="match", cascade="all, delete-orphan")
    summaries: Mapped[List["InningsSummary"]] = relationship(back_populates="match", cascade="all, delete-orphan")


class Ball(Base):
    __tablename__ = "balls"
    __table_args__ = (
        UniqueConstraint("match_id", "seq", name="uq_balls_match_seq"),
        Index("ix_balls_match_innings_over", "match_id", "innings", "over"),
        Index("ix_balls_match_seq", "match_id", "seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(String(64), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    innings: Mapped[int] = mapped_column(Integer, nullable=False)
    over: Mapped[int] = mapped_column(Integer, nullable=False)
    ball_in_over: Mapped[int] = mapped_column(Integer, nullable=False)
    is_legal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    runs_batter: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    runs_extras: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extra_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    total_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_wicket: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    wicket_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    batter: Mapped[str] = mapped_column(String(100), nullable=False)
    bowler: Mapped[str] = mapped_column(String(100), nullable=False)
    commentary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    innings_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    innings_wickets: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    innings_legal_balls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    match: Mapped["Match"] = relationship(back_populates="balls")


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        UniqueConstraint("match_id", "user_id", "innings", "over", name="uq_prediction_user_over"),
        Index("ix_predictions_match_innings_over", "match_id", "innings", "over"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(String(64), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    innings: Mapped[int] = mapped_column(Integer, nullable=False)
    over: Mapped[int] = mapped_column(Integer, nullable=False)
    bucket: Mapped[str] = mapped_column(String(10), nullable=False)
    actual_runs: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actual_bucket: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    points: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    scored_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    match: Mapped["Match"] = relationship(back_populates="predictions")
    user: Mapped["User"] = relationship(back_populates="predictions")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_match_created", "match_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(String(64), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    user_name: Mapped[str] = mapped_column(String(120), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    match: Mapped["Match"] = relationship(back_populates="chat_messages")
    user: Mapped["User"] = relationship(back_populates="chat_messages")


class InningsSummary(Base):
    __tablename__ = "innings_summaries"
    __table_args__ = (UniqueConstraint("match_id", "innings", name="uq_summary_match_innings"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(String(64), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    innings: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    highlights: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    match: Mapped["Match"] = relationship(back_populates="summaries")

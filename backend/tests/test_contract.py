"""Contract tests for Krikbuzz Live API and WebSocket."""

from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient

# Configure isolated test environment BEFORE importing app modules.
_TMP_DB = os.path.join(tempfile.gettempdir(), "krikbuzz_test_contract.db")
if os.path.exists(_TMP_DB):
    os.remove(_TMP_DB)

os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB}"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"  # fallback to in-process bus
os.environ["JWT_SECRET"] = "test-jwt-secret-key-at-least-32-characters-long"
os.environ["ENABLE_SIMULATOR"] = "false"
os.environ["DEMO_OVERS_PER_INNINGS"] = "3"
os.environ["SEED_ADMIN_EMAIL"] = "admin@krikbuzz.live"
os.environ["SEED_ADMIN_PASSWORD"] = "AdminPass123!"
os.environ["SEED_FAN_EMAIL"] = "fan@krikbuzz.live"
os.environ["SEED_FAN_PASSWORD"] = "FanPass123!"
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["ENVIRONMENT"] = "test"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Ball, Match  # noqa: E402
from app.prediction_service import (  # noqa: E402
    bucket_for_runs,
    points_for_prediction,
    score_completed_over,
)
from app.simulator import seed_initial_data  # noqa: E402


@pytest.fixture(scope="module")
def client():
    init_db()
    with SessionLocal() as db:
        seed_initial_data(db)
    with TestClient(app) as tc:
        yield tc


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "token" in data and "user" in data
    return data


def test_health(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_auth_signup_login_and_rbac(client: TestClient):
    # Signup ignores any role field and always creates 'fan'
    s_resp = client.post(
        "/api/auth/signup",
        json={
            "email": "newfan@example.com",
            "password": "StrongPassword123!",
            "name": "New Fan",
            "role": "admin",
        },
    )
    assert s_resp.status_code == 201, s_resp.text
    signup_data = s_resp.json()
    assert signup_data["user"]["role"] == "fan"
    assert signup_data["token"]

    # Duplicate email rejected
    dup = client.post(
        "/api/auth/signup",
        json={"email": "newfan@example.com", "password": "StrongPassword123!", "name": "Dup"},
    )
    assert dup.status_code == 409

    # Bad login rejected
    bad = client.post(
        "/api/auth/login",
        json={"email": "newfan@example.com", "password": "wrong"},
    )
    assert bad.status_code == 401

    # Simulate endpoint RBAC
    assert client.post("/api/matches/demo/simulate").status_code == 401

    fan_headers = {"Authorization": f"Bearer {signup_data['token']}"}
    assert client.post("/api/matches/demo/simulate", headers=fan_headers).status_code == 403

    admin = _login(client, "admin@krikbuzz.live", "AdminPass123!")
    assert admin["user"]["role"] == "admin"
    admin_headers = {"Authorization": f"Bearer {admin['token']}"}

    sim_resp = client.post("/api/matches/demo/simulate", headers=admin_headers)
    assert sim_resp.status_code == 200, sim_resp.text
    ball = sim_resp.json()
    assert ball["seq"] == 1
    assert ball["match_id"] == "demo"


def test_matches_and_balls_since_replay(client: TestClient):
    admin = _login(client, "admin@krikbuzz.live", "AdminPass123!")
    headers = {"Authorization": f"Bearer {admin['token']}"}

    # Generate 4 more deliveries
    for _ in range(4):
        assert client.post("/api/matches/demo/simulate", headers=headers).status_code == 200

    matches_resp = client.get("/api/matches")
    assert matches_resp.status_code == 200
    matches = matches_resp.json()
    assert any(m["id"] == "demo" for m in matches)

    all_balls = client.get("/api/matches/demo/balls?since=0").json()["balls"]
    assert len(all_balls) >= 5
    seqs = [b["seq"] for b in all_balls]
    assert seqs == sorted(seqs)
    assert seqs == list(range(1, len(all_balls) + 1))

    # Replay strictly after seq=2
    since_2 = client.get("/api/matches/demo/balls?since=2").json()["balls"]
    assert all(b["seq"] > 2 for b in since_2)
    assert len(since_2) == len(all_balls) - 2


def test_ws_replay_and_dedup(client: TestClient):
    with client.websocket_connect("/ws?matchId=demo&since=2") as ws:
        first = ws.receive_json()
        assert first["type"] == "ball"
        assert first["seq"] == 3
        second = ws.receive_json()
        assert second["type"] == "ball"
        assert second["seq"] == 4


def test_prediction_locking_uniqueness_and_scoring(client: TestClient):
    fan = _login(client, "fan@krikbuzz.live", "FanPass123!")
    headers = {"Authorization": f"Bearer {fan['token']}"}

    # Over 1 has already started -> must be locked (409)
    locked = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "6-10"},
        headers=headers,
    )
    assert locked.status_code == 409

    # Invalid bucket -> 422
    invalid = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 3, "bucket": "100+"},
        headers=headers,
    )
    assert invalid.status_code == 422

    # Valid future over prediction -> 201
    ok = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 3, "bucket": "6-10"},
        headers=headers,
    )
    assert ok.status_code == 201, ok.text

    # Duplicate prediction for same fan/over -> 409
    dup = client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 3, "bucket": "0-5"},
        headers=headers,
    )
    assert dup.status_code == 409

    # Verify bucket & scoring math
    assert bucket_for_runs(0) == "0-5"
    assert bucket_for_runs(5) == "0-5"
    assert bucket_for_runs(6) == "6-10"
    assert bucket_for_runs(10) == "6-10"
    assert bucket_for_runs(11) == "11+"
    assert points_for_prediction("6-10", "6-10") == 10
    assert points_for_prediction("6-10", "0-5") == 3
    assert points_for_prediction("6-10", "11+") == 3
    assert points_for_prediction("0-5", "11+") == 0

    # Score innings 1 over 3 via DB balls and check leaderboard
    with SessionLocal() as db:
        match = db.query(Match).filter(Match.id == "demo").one()
        next_seq = match.last_seq + 1
        db.add(
            Ball(
                match_id="demo",
                seq=next_seq,
                innings=1,
                over=3,
                ball_in_over=1,
                is_legal=True,
                runs_batter=8,
                runs_extras=0,
                total_runs=8,
                is_wicket=False,
                batter="V. Kohli",
                bowler="M. Starc",
                commentary="Test delivery worth 8 runs.",
                innings_runs=8,
                innings_wickets=0,
                innings_legal_balls=13,
            )
        )
        match.last_seq = next_seq
        db.commit()

        scored_first = score_completed_over(db, "demo", 1, 3)
        assert scored_first == 1
        # Atomic idempotency: second call scores 0
        scored_second = score_completed_over(db, "demo", 1, 3)
        assert scored_second == 0

    lb_resp = client.get("/api/matches/demo/leaderboard")
    assert lb_resp.status_code == 200
    lb = lb_resp.json()["leaderboard"]
    assert len(lb) >= 1
    assert lb[0]["points"] == 10
    assert lb[0]["exact_hits"] == 1


def test_chat_moderation_and_rate_limit(client: TestClient):
    fan = _login(client, "fan@krikbuzz.live", "FanPass123!")
    headers = {"Authorization": f"Bearer {fan['token']}"}

    # Abuse blocked with 422
    abusive = client.post(
        "/api/matches/demo/chat",
        json={"text": "you are an idiot"},
        headers=headers,
    )
    assert abusive.status_code == 422

    # Note: abusive message counted toward rate limit window in our route (wait: 5 allowed per 10s).
    # Create a fresh fan to cleanly verify 5 allowed then 6th => 429.
    s = client.post(
        "/api/auth/signup",
        json={"email": "rlfan@example.com", "password": "Password123!", "name": "RL Fan"},
    ).json()
    rl_headers = {"Authorization": f"Bearer {s['token']}"}

    for i in range(5):
        r = client.post(
            "/api/matches/demo/chat",
            json={"text": f"Great shot #{i + 1}!"},
            headers=rl_headers,
        )
        assert r.status_code == 201, r.text

    sixth = client.post(
        "/api/matches/demo/chat",
        json={"text": "Too fast message!"},
        headers=rl_headers,
    )
    assert sixth.status_code == 429


def test_grounded_ask_and_refusal(client: TestClient):
    # Answerable question grounded in DB
    ans = client.post(
        "/api/matches/demo/ask",
        json={"question": "What is the current run rate and score?"},
    )
    assert ans.status_code == 200
    text = ans.json()["answer"].lower()
    assert "run rate" in text or "india" in text

    # Unanswerable question must be explicitly refused
    refusal = client.post(
        "/api/matches/demo/ask",
        json={"question": "What will the weather forecast be tomorrow in London?"},
    )
    assert refusal.status_code == 200
    r_text = refusal.json()["answer"].lower()
    assert "cannot answer" in r_text or "not available" in r_text


def test_database_url_normalization_uses_psycopg_v3():
    from app.db import _build_engine, normalize_database_url

    u1 = normalize_database_url(
        "postgres://user:pass@host.neon.tech:5432/neondb?sslmode=require&channel_binding=require"
    )
    assert u1 == "postgresql+psycopg://user:pass@host.neon.tech:5432/neondb?sslmode=require"

    u2 = normalize_database_url("postgresql://user:pass@localhost:5432/krikbuzz?sslmode=require")
    assert u2 == "postgresql+psycopg://user:pass@localhost:5432/krikbuzz?sslmode=require"

    for raw in (
        "postgres://user:pass@localhost:5432/db?sslmode=require",
        "postgresql://user:pass@localhost:5432/db?sslmode=require&channel_binding=require",
    ):
        eng = _build_engine(raw)
        try:
            assert eng.dialect.driver == "psycopg"
            assert "sslmode=require" in str(eng.url)
            assert "channel_binding" not in str(eng.url)
        finally:
            eng.dispose()

"""WebSocket fan-out load test: 50 concurrent clients receiving balls in <1s."""

from __future__ import annotations

import asyncio
import os
import tempfile
import time

import pytest
from starlette.testclient import TestClient

_TMP_DB = os.path.join(tempfile.gettempdir(), "krikbuzz_test_ws_load.db")
if os.path.exists(_TMP_DB):
    os.remove(_TMP_DB)

os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB}"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"  # in-process bus fallback for test
os.environ["JWT_SECRET"] = "test-jwt-secret-key-at-least-32-characters-long"
os.environ["ENABLE_SIMULATOR"] = "false"
os.environ["DEMO_OVERS_PER_INNINGS"] = "5"
os.environ["SEED_ADMIN_EMAIL"] = "admin@krikbuzz.live"
os.environ["SEED_ADMIN_PASSWORD"] = "AdminPass123!"
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["ENVIRONMENT"] = "test"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.redis_bus import bus  # noqa: E402
from app.simulator import seed_initial_data  # noqa: E402


@pytest.mark.asyncio
async def test_50_clients_sub_second_fanout():
    init_db()
    with SessionLocal() as db:
        seed_initial_data(db)

    num_clients = 50
    queues = []
    contexts = []

    for _ in range(num_clients):
        cm = bus.subscribe("demo")
        q = await cm.__aenter__()
        contexts.append(cm)
        queues.append(q)

    try:
        payload = {
            "type": "ball",
            "seq": 1,
            "matchId": "demo",
            "ball": {"seq": 1, "total_runs": 4, "commentary": "FOUR!"},
        }
        start = time.perf_counter()
        await bus.publish("demo", payload)

        received = await asyncio.gather(
            *[asyncio.wait_for(q.get(), timeout=1.0) for q in queues]
        )
        elapsed = time.perf_counter() - start

        assert len(received) == num_clients
        assert all(msg["type"] == "ball" and msg["seq"] == 1 for msg in received)
        assert elapsed < 1.0, f"Fan-out took {elapsed:.3f}s (>1.0s SLA)"
    finally:
        for cm in contexts:
            await cm.__aexit__(None, None, None)


def test_ws_endpoint_strictly_increasing_seq():
    init_db()
    with SessionLocal() as db:
        seed_initial_data(db)

    with TestClient(app) as tc:
        admin = tc.post(
            "/api/auth/login",
            json={"email": "admin@krikbuzz.live", "password": "AdminPass123!"},
        ).json()
        headers = {"Authorization": f"Bearer {admin['token']}"}

        # Seed 3 balls before connecting
        for _ in range(3):
            assert tc.post("/api/matches/demo/simulate", headers=headers).status_code == 200

        with tc.websocket_connect("/ws?matchId=demo&since=0") as ws:
            seen = []
            for _ in range(3):
                msg = ws.receive_json()
                assert msg["type"] == "ball"
                seen.append(msg["seq"])

            assert seen == sorted(seen)
            assert len(seen) == len(set(seen))
            assert seen == [1, 2, 3]

# Krikbuzz Live

Real-time ball-by-ball cricket companion built with **FastAPI + PostgreSQL + Redis + React (Vite + TypeScript)**.

## Quick Start (Docker Compose)

Runs PostgreSQL, Redis, **2 FastAPI instances** (`api-1` on `:8001`, `api-2` on `:8002`) connected via Redis Pub/Sub, and the React frontend on `:5173`:

```bash
docker compose up --build
```

- Frontend: `http://localhost:5173`
- API Instance 1 (simulator leader): `http://localhost:8001/api/health`
- API Instance 2 (WS fan-out peer): `http://localhost:8002/api/health`
- WebSocket (either instance): `ws://localhost:8001/ws?matchId=demo&since=0` or `ws://localhost:8002/ws?matchId=demo&since=0`

## Local Development (Without Docker)

### Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your DATABASE_URL, REDIS_URL, and a strong JWT_SECRET
uvicorn app.main:app --reload --port 8001
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

## Running Tests

```bash
cd backend
pytest -v tests/test_contract.py tests/test_ws_load.py
```

## Seed / Test Logins

Configured via environment variables (see `backend/.env.example`):

| Role  | Email | Password | Notes |
| --- | --- | --- | --- |
| `admin` | `admin@krikbuzz.live` | `AdminPass123!` | Can trigger `POST /api/matches/:id/simulate` |
| `fan` | `fan@krikbuzz.live` | `FanPass123!` | Can predict, chat, and ask match AI |

> Change all passwords and `JWT_SECRET` before deploying to production. No secrets are committed to the repository.

## Feature Status

| ID | Feature | Status |
| --- | --- | --- |
| M1 | Auth & RBAC (`argon2id`, JWT Bearer, server-side `require_role("admin")`) | Done |
| M2 | Live feed (`asyncio` simulator for `demo`, ~2.5s/ball, legal balls vs wides/no-balls) | Done |
| M3 | Realtime WS fan-out (<1s to 50+ clients), reconnect replay (`since=<seq>`) + dedup | Done |
| M4 | Over predictions (`0-5`, `6-10`, `11+`), over lock, 1/fan/over, atomic scoring (`10`/`3`), leaderboard | Done |
| M5 | Fan chat with Redis sliding-window rate limit (`5/10s` -> `429`) and moderation (`422`) | Done |
| M6 | AI 1-line commentary, DB-grounded Q&A with explicit refusal, Nemotron + deterministic fallback | Done |
| M7 | Mobile-first React UI, loading/empty/error states, keyboard & screen-reader basics, in-memory token | Done |
| G1 | 2-instance WebSocket scaling via Redis Pub/Sub (`docker-compose.yml`) | Done |
| G2 | AI innings summary with 3 highlights emitted and persisted on innings end | Done |

## API Contract

- `GET /api/health` -> `{"status": "ok"}`
- `POST /api/auth/signup` `{email, password, name}` -> `{"token": "...", "user": {...}}`
- `POST /api/auth/login` `{email, password}` -> `{"token": "...", "user": {...}}`
- `GET /api/matches`
- `GET /api/matches/:id/balls?since=<seq>` -> `{"balls": [...]}`
- `WS /ws?matchId=<id>&since=<seq>`
- `POST /api/matches/:id/predictions` `{innings, over, bucket}`
- `GET /api/matches/:id/leaderboard`
- `POST /api/matches/:id/chat` `{text}`
- `POST /api/matches/:id/ask` `{question}` -> `{"answer": "..."}`
- `POST /api/matches/:id/simulate` (`admin` role only)

## AI Usage Log

- **OpenRouter model:** `nvidia/nemotron-3.5-super-vl:free` (optional via `OPENROUTER_API_KEY`; optional reasoning flag via `OPENROUTER_REASONING_ENABLED`).
- **Used for:**
  - `POST /api/matches/:id/ask`: Receives pre-computed JSON stats from PostgreSQL/SQLAlchemy only; strict timeout (`6s`) + deterministic fallback when unavailable or unconfigured.
  - `G2` innings summary: Returns JSON with `summary` and 3 `highlights` grounded in innings totals; falls back to deterministic template.
  - Chat moderation: Fast local regex/pattern filter first; optional Nemotron check on longer messages with short timeout (`2.5s`) so free-tier quotas never block live chat.
- **Ball-by-ball commentary:** Generated deterministically from delivery fields so the live feed is non-blocking and sub-millisecond.

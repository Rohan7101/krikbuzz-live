# Krikbuzz Live — Architecture

## System Overview

```mermaid
flowchart LR
    Client["React (Vite + TS) Clients (50+)"]
    API1["FastAPI Instance 1 (:8001) + Simulator Leader"]
    API2["FastAPI Instance 2 (:8002)"]
    PG[("PostgreSQL 16 (Source of Truth)")]
    RD[("Redis 7 (Pub/Sub, Rate Limit, Leader Lock)")]
    OR["OpenRouter (Nemotron Free, Optional + Timeout)"]

    Client -- "REST + WS" --> API1
    Client -- "REST + WS" --> API2
    API1 -- "SQLAlchemy 2.0" --> PG
    API2 -- "SQLAlchemy 2.0" --> PG
    API1 -- "Publish / Subscribe" --> RD
    API2 -- "Subscribe / Rate Limit" --> RD
    API1 -. "Grounded Ask / Summary / Moderation" .-> OR
    API2 -. "Grounded Ask / Summary / Moderation" .-> OR
```

## Data Model

- **`users`**: `id`, `email` (unique, indexed), `name`, `password_hash` (argon2id), `role` (`fan` | `admin`), `created_at`.
- **`matches`**: `id` (`"demo"`), `title`, `team_a`, `team_b`, `venue`, `overs_per_innings`, `status`, `current_innings`, `batting_team`, `bowling_team`, `last_seq`, `target`, `result_text`, `updated_at`.
- **`balls`**: `id`, `match_id` (FK), `seq` (unique per match via `uq_balls_match_seq`), `innings`, `over`, `ball_in_over`, `is_legal`, `runs_batter`, `runs_extras`, `extra_type`, `total_runs`, `is_wicket`, `wicket_type`, `batter`, `bowler`, `commentary`, `innings_runs`, `innings_wickets`, `innings_legal_balls`, `created_at`.
  - Indexes: `(match_id, seq)` for fast replay; `(match_id, innings, over)` for over locks and scoring.
- **`predictions`**: `id`, `match_id` (FK), `user_id` (FK), `innings`, `over`, `bucket` (`0-5` | `6-10` | `11+`), `actual_runs`, `actual_bucket`, `points`, `scored_at`, `created_at`.
  - Unique constraint: `uq_prediction_user_over (match_id, user_id, innings, over)`.
- **`chat_messages`**: `id`, `match_id` (FK), `user_id` (FK), `user_name`, `text`, `created_at`.
- **`innings_summaries`**: `id`, `match_id` (FK), `innings`, `summary`, `highlights` (JSON list of 3 strings), `created_at`.

## Reconnect Replay & Deduplication Flow

When a client connects or reconnects to `/ws?matchId=<id>&since=<seq>`:

1. **Subscribe first** to Redis Pub/Sub channel `krikbuzz:match:<id>` into an in-memory `asyncio.Queue` **before** touching the database. This prevents the gap where a ball is committed between DB query completion and Pub/Sub subscription.
2. **Replay from DB**: query `SELECT * FROM balls WHERE match_id = :id AND seq > :since ORDER BY seq ASC` and stream each row while tracking `last_sent_seq`.
3. **Drain and deduplicate buffer**: sort any `"ball"` messages buffered during step 2 by `seq` and drop every event where `seq <= last_sent_seq`.
4. **Live stream**: forward subsequent events while enforcing `seq > last_sent_seq` for `"ball"` events so delivery order is strictly increasing and duplicate-free.

## Anti-Hallucination Design (`POST /api/matches/:id/ask`)

1. All stats (`runs`, `wickets`, `overs`, `run_rate`, `extras`, `wides`, `no_balls`, `fours`, `sixes`, batter stats, bowler stats, over totals) are computed **deterministically from stored DB rows** first.
2. An explicit unanswerability check rejects questions about unavailable data (weather, pitch report, future winner, external stats, player bios, etc.) immediately without calling the LLM.
3. If `OPENROUTER_API_KEY` is configured, only the computed JSON facts are passed to `nvidia/nemotron-3.5-super-vl:free` with a strict system prompt and a `6s` timeout (reasoning mode toggleable via `OPENROUTER_REASONING_ENABLED`).
4. Any timeout, HTTP error, or free-tier quota limit falls back to a deterministic grounded answer builder so the response never fails or invents numbers.

## Scaling to 100,000 Concurrent Fans

At 100k concurrent WebSocket viewers, the first bottlenecks would be:

1. **Per-connection RAM & event loop fan-out on Python/FastAPI**: 100k Python WS coroutines with per-connection Redis Pub/Sub sockets would exhaust memory and Redis client limits.
   - *Fix*: One shared Redis subscriber per API worker broadcasting to local sockets in memory, and/or terminate WebSockets on a lightweight edge fan-out tier (Go/Node/Cloudflare Durable Objects/Managed WS).
2. **Redis Pub/Sub client count & single-threaded broadcast**: Redis Pub/Sub is fire-and-forget and O(N subscribers).
   - *Fix*: Use Redis Streams/Kafka for durable ordered events + a fan-out tier (one subscriber per pod).
3. **Replay storm on reconnect**: If a deployment restarts or network blips, 100k clients hitting `SELECT * FROM balls WHERE seq > since` simultaneously will saturate PostgreSQL.
   - *Fix*: Jittered exponential backoff, CDN/Redis caching of recent ball ranges, and read replicas.
4. **PostgreSQL write/read contention**: Leader-locked single writer prevents `seq` races, while read replicas serve `/api/matches` and `/api/matches/:id/balls`.

## Security Trade-Offs

- **Password hashing**: Argon2id via `argon2-cffi`.
- **Auth tokens**: JWT Bearer signed with `HS256` and required `JWT_SECRET` (minimum 16 chars, fail-fast on startup). Returned in `{"token", "user"}` for contract compatibility; frontend stores the token strictly in **React memory** (not `localStorage`) to reduce XSS token-exfiltration risk, trading off persistence across full page reloads.
- **RBAC**: Enforced server-side via `require_role("admin")` on `POST /api/matches/:id/simulate`; signup always assigns `"fan"`.
- **SQL & XSS**: SQLAlchemy 2.0 bound queries only; React JSX escaping everywhere (no `dangerouslySetInnerHTML`).
- **CORS**: Explicit origin list from `CORS_ORIGINS`; wildcard `*` forbidden in production.
- **Logging**: Custom `SecretRedactingFilter` scrubs tokens, bearer headers, passwords, and API keys from logs.

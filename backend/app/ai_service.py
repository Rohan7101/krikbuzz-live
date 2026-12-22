"""Grounded AI service: commentary, moderation, Q&A, and innings summaries.

Every feature has deterministic local logic and strict timeouts when calling
OpenRouter (`nvidia/nemotron-3.5-lightning:free`), so free-tier quotas or
network outages never block the live cricket feed.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Ball, Match

logger = logging.getLogger(__name__)


# ---- Formatting helpers ----

def format_overs(legal_balls: int) -> str:
    return f"{legal_balls // 6}.{legal_balls % 6}"


def compute_run_rate(runs: int, legal_balls: int) -> float:
    if legal_balls <= 0:
        return 0.0
    return round((runs * 6.0) / legal_balls, 2)


# ---- Non-blocking 1-line commentary (varied templates, grounded in ball data) ----

_COMMENTARY_TEMPLATES: Dict[str, List[str]] = {
    "wicket": [
        "WICKET! {bowler} breaks through — {batter} departs ({how}). Score {score}.",
        "OUT! Big moment as {bowler} removes {batter} ({how}). Now {score}.",
        "TIMBER/GONE! {batter} has to walk back ({how}) off {bowler}. {score}.",
        "Strike! {bowler} gets the key scalp of {batter} ({how}). {score}.",
        "Huge wicket! {batter} falls ({how}), {bowler} celebrates. Score {score}.",
        "Breakthrough! {bowler} outsmarts {batter} ({how}) under pressure. {score}.",
        "Wicket tumbles! {batter} dismissed ({how}) against {bowler}. Now {score}.",
    ],
    "wide": [
        "Wide down the leg side from {bowler}; {total} extra(s) added. Score {score}.",
        "Wayward from {bowler} — umpire signals wide, {total} run(s) to the total. {score}.",
        "Strays off line! {bowler} gives away a wide ({total} extra). Now {score}.",
        "Called wide by the umpire. Free run(s) ({total}) off {bowler}. Score {score}.",
        "Too wide from {bowler}, {batter} leaves it alone ({total} extra). {score}.",
        "Extra run gifted as {bowler} drifts outside the tramline. {score}.",
    ],
    "no_ball": [
        "No-ball by {bowler}! Overstepped — {total} total run(s) on the board. {score}.",
        "Sirens! {bowler} bowls a no-ball, {total} run(s) added to {score}.",
        "Freebie! No-ball from {bowler}, batting side takes {total} run(s). {score}.",
        "Front foot over the line from {bowler}. No-ball costs {total} run(s). {score}.",
        "Costly mistake by {bowler} — no-ball adds {total} to the total ({score}).",
        "No-ball called! {batter} profits as {total} run(s) count. Score {score}.",
    ],
    "six": [
        "SIX! {batter} launches {bowler} high over the rope! Score {score}.",
        "BOOM! Clean strike from {batter} off {bowler} — maximum! {score}.",
        "Out of the park! {batter} sends {bowler} deep into the stands. {score}.",
        "Massive hit! {batter} clears the boundary comfortably off {bowler}. {score}.",
        "Stand and deliver! {batter} smokes {bowler} for six. Score {score}.",
        "Towering maximum! {bowler} misses the mark and {batter} punishes it. {score}.",
        "Into the crowd! {batter} brings out the big swing against {bowler}. {score}.",
    ],
    "four": [
        "FOUR! {batter} threads the gap past cover off {bowler}. Score {score}.",
        "Crisp boundary! {batter} drives {bowler} cleanly to the fence. {score}.",
        "Shot! {batter} finds the rope with textbook timing off {bowler}. {score}.",
        "Raced away! Four runs as {batter} punishes a loose ball from {bowler}. {score}.",
        "Classy from {batter} — pierced the infield off {bowler} for four. {score}.",
        "One bounce and over! {batter} collects four against {bowler}. {score}.",
        "Pulled away cleanly to the boundary by {batter} off {bowler}. {score}.",
    ],
    "dot": [
        "Dot ball. {bowler} keeps {batter} pinned down. Score {score}.",
        "No run — tight line from {bowler}, defended solidly by {batter}. {score}.",
        "Beat the bat! {bowler} asks tough questions of {batter}. {score}.",
        "Good pressure from {bowler}; {batter} pushes straight to the fielder. {score}.",
        "Watchful from {batter}, respects the length from {bowler}. Dot ball. {score}.",
        "Sharp delivery! {batter} can only block {bowler} back down the pitch. {score}.",
        "Squeeze is on — {bowler} concedes nothing to {batter}. {score}.",
        "Back of a length, tucked straight to square leg. No run. {score}.",
    ],
    "single": [
        "{batter} nudges {bowler} into the gap for a quick single. Score {score}.",
        "Smart rotation — {batter} works {bowler} away for 1. {score}.",
        "Tapped into the off side, {batter} steals a single off {bowler}. {score}.",
        "Kept the board ticking! {batter} takes 1 against {bowler}. {score}.",
        "Soft hands from {batter}, easy single off {bowler}. Now {score}.",
        "Driven down to long-on for a controlled single. {score}.",
        "Quick call and {batter} gets home comfortably for 1 off {bowler}. {score}.",
    ],
    "double": [
        "Good running! {batter} pushes {bowler} into the deep for 2. Score {score}.",
        "Two runs taken cleanly as {batter} places {bowler} well. {score}.",
        "Hard sprint back for the second! {batter} takes 2 off {bowler}. {score}.",
        "Nice placement in the gap — comfortable brace off {bowler}. {score}.",
        "Worked behind square, {batter} picks up a sharp couple. {score}.",
        "Hustle between the wickets! {batter} grabs 2 more. Score {score}.",
    ],
    "other": [
        "{batter} picks up {runs} runs off {bowler} with crisp running. Score {score}.",
        "Excellent placement — {batter} collects {runs} against {bowler}. {score}.",
        "Three taken! {batter} finds the outfield space off {bowler}. {score}.",
        "Tireless running yields {runs} runs off {bowler}. Now {score}.",
        "Driven into the deep, {batter} sprints back for {runs}. {score}.",
        "{batter} cash in for {runs} runs off {bowler}. Score {score}.",
    ],
}


def generate_ball_commentary(
    batter: str,
    bowler: str,
    runs_batter: int,
    runs_extras: int,
    extra_type: Optional[str],
    total_runs: int,
    is_wicket: bool,
    wicket_type: Optional[str],
    innings_runs: int,
    innings_wickets: int,
    seq: int = 0,
) -> str:
    """Deterministic, fast, varied 1-line commentary strictly grounded in ball data."""
    if is_wicket:
        key = "wicket"
    elif extra_type == "wide":
        key = "wide"
    elif extra_type == "no_ball":
        key = "no_ball"
    elif runs_batter == 6:
        key = "six"
    elif runs_batter == 4:
        key = "four"
    elif runs_batter == 0:
        key = "dot"
    elif runs_batter == 1:
        key = "single"
    elif runs_batter == 2:
        key = "double"
    else:
        key = "other"

    pool = _COMMENTARY_TEMPLATES[key]
    idx = (seq + innings_runs * 3 + innings_wickets * 5 + total_runs * 7) % len(pool)
    template = pool[idx]
    score = f"{innings_runs}/{innings_wickets}"

    return template.format(
        batter=batter,
        bowler=bowler,
        how=wicket_type or "out",
        total=total_runs,
        extras=runs_extras,
        runs=runs_batter,
        score=score,
    )


# ---- Chat moderation (local fast path + optional Nemotron fallback) ----

_ABUSE_PATTERNS = [
    r"\b(fuck|shit|bitch|asshole|bastard|dickhead|motherfucker|slut|whore|cunt|retard|idiot|moron|stfu|kys)\b",
    r"\b(kill yourself|die in a fire|hate you all|go die|scammer|cheat|rigged|fixed match you)\b",
    r"\b(nigger|faggot|chinki|paki|kike|spic)\b",
    r"\b(madarchod|behenchod|chutiya|bhosdike|harami|randi|gandu)\b",
]
_COMPILED_ABUSE = [re.compile(p, re.IGNORECASE) for p in _ABUSE_PATTERNS]
_SPAM_REPEAT = re.compile(r"(.)\1{10,}")


def deterministic_moderate(text: str) -> Tuple[bool, str]:
    """Returns (is_allowed, reason)."""
    cleaned = text.strip()
    if not cleaned:
        return False, "Message cannot be empty."
    if _SPAM_REPEAT.search(cleaned):
        return False, "Message blocked by moderation (repeated spam characters)."
    for pat in _COMPILED_ABUSE:
        if pat.search(cleaned):
            return False, "Message blocked by moderation (abusive or harassing language)."
    return True, "ok"


async def _call_openrouter(
    messages: List[Dict[str, Any]],
    max_tokens: int = 200,
    timeout_seconds: Optional[float] = None,
    use_reasoning: bool = False,
) -> Optional[str]:
    settings = get_settings()
    if not settings.openrouter_api_key:
        return None

    timeout = timeout_seconds if timeout_seconds is not None else settings.openrouter_timeout_seconds
    url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
    }
    payload: Dict[str, Any] = {
        "model": settings.openrouter_model,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    if use_reasoning and settings.openrouter_reasoning_enabled:
        payload["reasoning"] = {"enabled": True}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                logger.warning("OpenRouter returned status %s", resp.status_code)
                return None
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return None
            content = choices[0].get("message", {}).get("content", "")
            return content.strip() if isinstance(content, str) and content.strip() else None
    except Exception as exc:
        logger.warning("OpenRouter request failed/timed out: %s", exc)
        return None


async def moderate_chat_message(text: str) -> Tuple[bool, str]:
    """Deterministic filter first; optional Nemotron check for longer borderline text."""
    allowed, reason = deterministic_moderate(text)
    if not allowed:
        return False, reason

    # Only consult LLM on longer free-form text if key is configured.
    settings = get_settings()
    if settings.openrouter_api_key and len(text.split()) >= 4:
        verdict = await _call_openrouter(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a cricket fan chat moderator. Reply ONLY with 'ALLOW' or 'BLOCK'. "
                        "Block harassment, hate speech, threats, slurs, or abusive attacks. "
                        "Allow normal cricket banter and cheering."
                    ),
                },
                {"role": "user", "content": text},
            ],
            max_tokens=5,
            timeout_seconds=min(settings.openrouter_timeout_seconds, 2.5),
        )
        if verdict and verdict.upper().startswith("BLOCK"):
            return False, "Message blocked by AI moderation."

    return True, "ok"


# ---- Grounded stats computation from DB rows ----

def compute_match_facts(db: Session, match: Match) -> Dict[str, Any]:
    balls = db.execute(
        select(Ball).where(Ball.match_id == match.id).order_by(Ball.seq.asc())
    ).scalars().all()

    innings_stats: Dict[int, Dict[str, Any]] = {}
    batting_stats: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"runs": 0, "balls_faced": 0, "fours": 0, "sixes": 0, "dismissals": 0}
    )
    bowling_stats: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"runs_conceded": 0, "legal_balls": 0, "wickets": 0, "wides": 0, "no_balls": 0}
    )
    over_totals: Dict[str, int] = defaultdict(int)
    wicket_events: List[Dict[str, Any]] = []

    total_fours = 0
    total_sixes = 0
    total_wides = 0
    total_no_balls = 0
    total_extras = 0

    for b in balls:
        inn = innings_stats.setdefault(
            b.innings,
            {
                "innings": b.innings,
                "runs": 0,
                "wickets": 0,
                "legal_balls": 0,
                "extras": 0,
                "wides": 0,
                "no_balls": 0,
                "fours": 0,
                "sixes": 0,
                "batting_team": match.team_a if b.innings == 1 else match.team_b,
            },
        )
        inn["runs"] += b.total_runs
        inn["extras"] += b.runs_extras
        total_extras += b.runs_extras
        if b.is_legal:
            inn["legal_balls"] += 1
        if b.extra_type == "wide":
            inn["wides"] += 1
            total_wides += 1
            bowling_stats[b.bowler]["wides"] += 1
        elif b.extra_type == "no_ball":
            inn["no_balls"] += 1
            total_no_balls += 1
            bowling_stats[b.bowler]["no_balls"] += 1

        if b.runs_batter == 4:
            inn["fours"] += 1
            total_fours += 1
            batting_stats[b.batter]["fours"] += 1
        elif b.runs_batter == 6:
            inn["sixes"] += 1
            total_sixes += 1
            batting_stats[b.batter]["sixes"] += 1

        batting_stats[b.batter]["runs"] += b.runs_batter
        if b.is_legal:
            batting_stats[b.batter]["balls_faced"] += 1
            bowling_stats[b.bowler]["legal_balls"] += 1
        bowling_stats[b.bowler]["runs_conceded"] += b.total_runs

        if b.is_wicket:
            inn["wickets"] += 1
            batting_stats[b.batter]["dismissals"] += 1
            bowling_stats[b.bowler]["wickets"] += 1
            wicket_events.append(
                {
                    "seq": b.seq,
                    "innings": b.innings,
                    "over": b.over,
                    "ball_in_over": b.ball_in_over,
                    "batter": b.batter,
                    "bowler": b.bowler,
                    "wicket_type": b.wicket_type or "out",
                }
            )

        over_totals[f"inn{b.innings}_over{b.over}"] += b.total_runs

    for inn in innings_stats.values():
        inn["overs"] = format_overs(inn["legal_balls"])
        inn["run_rate"] = compute_run_rate(inn["runs"], inn["legal_balls"])

    current_inn = innings_stats.get(
        match.current_innings,
        {
            "innings": match.current_innings,
            "runs": 0,
            "wickets": 0,
            "legal_balls": 0,
            "overs": "0.0",
            "run_rate": 0.0,
            "extras": 0,
            "wides": 0,
            "no_balls": 0,
            "fours": 0,
            "sixes": 0,
            "batting_team": match.batting_team,
        },
    )

    last_ball = balls[-1] if balls else None

    return {
        "match_id": match.id,
        "title": match.title,
        "team_a": match.team_a,
        "team_b": match.team_b,
        "venue": match.venue,
        "status": match.status,
        "current_innings": match.current_innings,
        "batting_team": match.batting_team,
        "bowling_team": match.bowling_team,
        "target": match.target,
        "result_text": match.result_text,
        "total_balls_recorded": len(balls),
        "current_score": current_inn,
        "innings": list(innings_stats.values()),
        "totals": {
            "fours": total_fours,
            "sixes": total_sixes,
            "extras": total_extras,
            "wides": total_wides,
            "no_balls": total_no_balls,
            "wickets": len(wicket_events),
        },
        "batters": dict(batting_stats),
        "bowlers": dict(bowling_stats),
        "over_totals": dict(over_totals),
        "wickets": wicket_events,
        "last_ball": (
            {
                "seq": last_ball.seq,
                "innings": last_ball.innings,
                "over": last_ball.over,
                "batter": last_ball.batter,
                "bowler": last_ball.bowler,
                "total_runs": last_ball.total_runs,
                "commentary": last_ball.commentary,
            }
            if last_ball
            else None
        ),
    }


_UNANSWERABLE_KEYWORDS = [
    "weather", "rain", "temperature", "humidity", "forecast", "pitch report",
    "who will win", "predict who", "future", "next match", "world cup",
    "salary", "net worth", "age", "birthday", "wife", "girlfriend", "height",
    "umpires", "referee", "crowd", "attendance", "ticket", "viewership",
    "broadcast", "commentator", "coach", "sponsor", "prize money",
    "head to head", "previous season", "career average", "test match", "odi",
    "injury", "fitness", "stock price", "politics", "election",
]

_MATCH_KEYWORDS = [
    "score", "run", "runs", "wicket", "wickets", "over", "overs", "rate",
    "boundary", "boundaries", "four", "fours", "six", "sixes", "extra", "extras",
    "wide", "wides", "no ball", "no-ball", "batter", "batters", "batsman",
    "bowler", "bowlers", "top scorer", "highest", "most", "last ball", "latest",
    "innings", "target", "status", "team", "match", "summary", "who took",
    "who got out", "dismissed", "ball", "balls", "how many", "current",
]


def _is_unanswerable_question(question: str, facts: Dict[str, Any]) -> bool:
    q = question.lower()
    for phrase in _UNANSWERABLE_KEYWORDS:
        if phrase in q:
            return True

    # If the question mentions none of the match terms and none of the players/teams, refuse.
    player_names = [
        name.lower()
        for name in list(facts["batters"].keys()) + list(facts["bowlers"].keys())
    ]
    team_names = [facts["team_a"].lower(), facts["team_b"].lower()]
    if any(kw in q for kw in _MATCH_KEYWORDS):
        return False
    if any(p in q or p.split()[-1] in q for p in player_names):
        return False
    if any(t in q for t in team_names):
        return False
    return True


def _deterministic_ask_answer(question: str, facts: Dict[str, Any]) -> str:
    q = question.lower()
    cs = facts["current_score"]
    totals = facts["totals"]

    if facts["total_balls_recorded"] == 0:
        return "No balls have been recorded in this match yet, so there are no stored match statistics to answer that."

    # Last ball query
    if "last ball" in q or "latest ball" in q or "recent ball" in q:
        lb = facts["last_ball"]
        if lb:
            return (
                f"Latest ball (seq #{lb['seq']}, innings {lb['innings']}, over {lb['over']}): "
                f"{lb['commentary']}"
            )

    # Top scorer query
    if "top scorer" in q or "most runs" in q or "highest scorer" in q:
        if facts["batters"]:
            name, st = max(facts["batters"].items(), key=lambda kv: kv[1]["runs"])
            return (
                f"Top scorer from stored data is {name} with {st['runs']} runs "
                f"off {st['balls_faced']} legal balls ({st['fours']} fours, {st['sixes']} sixes)."
            )

    # Top wicket taker query
    if "most wickets" in q or "top bowler" in q or "leading wicket" in q:
        if facts["bowlers"]:
            name, st = max(facts["bowlers"].items(), key=lambda kv: (kv[1]["wickets"], -kv[1]["runs_conceded"]))
            return (
                f"Leading wicket-taker from stored data is {name} with {st['wickets']} wicket(s) "
                f"for {st['runs_conceded']} runs in {format_overs(st['legal_balls'])} overs."
            )

    # Specific player lookup
    for name, st in facts["batters"].items():
        if name.lower() in q or name.lower().split()[-1] in q:
            return (
                f"{name} (from stored match balls): {st['runs']} runs off {st['balls_faced']} "
                f"legal balls, {st['fours']} fours, {st['sixes']} sixes, "
                f"dismissed {st['dismissals']} time(s)."
            )
    for name, st in facts["bowlers"].items():
        if name.lower() in q or name.lower().split()[-1] in q:
            return (
                f"{name} (from stored match balls): {st['wickets']} wicket(s) for "
                f"{st['runs_conceded']} runs in {format_overs(st['legal_balls'])} overs "
                f"({st['wides']} wides, {st['no_balls']} no-balls)."
            )

    # Extras / wides / no-balls
    if "wide" in q or "no ball" in q or "no-ball" in q or "extra" in q:
        return (
            f"Extras recorded across the match: {totals['extras']} total runs "
            f"({totals['wides']} wide(s), {totals['no_balls']} no-ball(s))."
        )

    # Boundaries
    if "four" in q or "six" in q or "boundar" in q:
        return (
            f"Boundaries recorded in stored match data: {totals['fours']} four(s) "
            f"and {totals['sixes']} six(es)."
        )

    # Wickets
    if "wicket" in q or "who got out" in q or "dismissed" in q:
        return (
            f"Current innings has {cs['wickets']} wicket(s) down in {cs['overs']} overs. "
            f"Total wickets across the match: {totals['wickets']}."
        )

    # Run rate / overs / score
    inn1 = next((inn for inn in facts["innings"] if inn["innings"] == 1), None)
    inn2_context = ""
    if facts["current_innings"] == 2 and inn1 is not None:
        target = facts["target"] or (inn1["runs"] + 1)
        needed = max(target - cs["runs"], 0)
        inn2_context = (
            f" (Innings 1: {facts['team_a']} {inn1['runs']}/{inn1['wickets']} "
            f"in {inn1['overs']} ov; Target {target}, {needed} needed)."
        )

    if "run rate" in q or "rate" in q:
        return (
            f"Innings {facts['current_innings']} — {facts['batting_team']} run rate is "
            f"{cs['run_rate']:.2f} ({cs['runs']}/{cs['wickets']} in {cs['overs']} overs)."
            f"{inn2_context}"
        )

    return (
        f"Innings {facts['current_innings']} — {facts['batting_team']} are "
        f"{cs['runs']}/{cs['wickets']} in {cs['overs']} overs (RR {cs['run_rate']:.2f})."
        f"{inn2_context} Boundaries: {totals['fours']} fours, {totals['sixes']} sixes; "
        f"extras: {totals['extras']}."
    )


async def answer_match_question(db: Session, match: Match, question: str) -> str:
    """Answer strictly from stored DB match facts; refuse unanswerable questions."""
    facts = compute_match_facts(db, match)

    if _is_unanswerable_question(question, facts):
        return (
            "I cannot answer that from the stored match data. "
            "I can only answer questions about recorded scores, overs, run rates, "
            "wickets, boundaries, extras, batters, and bowlers in this match."
        )

    if facts["total_balls_recorded"] == 0:
        return (
            "No balls have been recorded in this match yet, so I cannot answer "
            "with match statistics."
        )

    fallback_answer = _deterministic_ask_answer(question, facts)

    settings = get_settings()
    if not settings.openrouter_api_key:
        return fallback_answer

    system_prompt = (
        "You are Krikbuzz Live's grounded cricket stats assistant. "
        "Answer ONLY using the exact JSON match facts provided below. "
        "NEVER invent numbers, players, external stats, weather, or predictions. "
        "If the question cannot be answered from the JSON facts, explicitly refuse "
        "and state that the information is not available in the stored match data. "
        "Keep the answer concise (1-3 sentences)."
    )
    llm_answer = await _call_openrouter(
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"MATCH_FACTS_JSON:\n{json.dumps(facts, default=str)}\n\nQUESTION: {question}",
            },
        ],
        max_tokens=180,
        use_reasoning=True,
    )
    return llm_answer if llm_answer else fallback_answer


# ---- Bonus G2: Innings Summary with 3 Highlights ----

async def generate_innings_summary(
    db: Session,
    match: Match,
    innings: int,
) -> Tuple[str, List[str]]:
    balls = db.execute(
        select(Ball)
        .where(Ball.match_id == match.id, Ball.innings == innings)
        .order_by(Ball.seq.asc())
    ).scalars().all()

    if not balls:
        return (
            f"Innings {innings} ended with no recorded deliveries.",
            [
                "No deliveries recorded.",
                "Run rate: 0.00.",
                "Wickets fallen: 0.",
            ],
        )

    last = balls[-1]
    batting_team = match.team_a if innings == 1 else match.team_b
    overs = format_overs(last.innings_legal_balls)
    rr = compute_run_rate(last.innings_runs, last.innings_legal_balls)
    fours = sum(1 for b in balls if b.runs_batter == 4)
    sixes = sum(1 for b in balls if b.runs_batter == 6)
    extras = sum(b.runs_extras for b in balls)

    batter_runs: Dict[str, int] = defaultdict(int)
    bowler_wkts: Dict[str, int] = defaultdict(int)
    for b in balls:
        batter_runs[b.batter] += b.runs_batter
        if b.is_wicket:
            bowler_wkts[b.bowler] += 1

    top_batter, top_batter_runs = max(batter_runs.items(), key=lambda kv: kv[1])
    top_bowler_line = (
        f"Top bowler: {max(bowler_wkts.items(), key=lambda kv: kv[1])[0]} "
        f"with {max(bowler_wkts.items(), key=lambda kv: kv[1])[1]} wicket(s)."
        if bowler_wkts
        else f"Bowling disciplined with {extras} extra run(s) conceded."
    )

    summary = (
        f"{batting_team} finished innings {innings} at {last.innings_runs}/{last.innings_wickets} "
        f"in {overs} overs (RR {rr:.2f})."
    )
    highlights = [
        f"Top scorer: {top_batter} scored {top_batter_runs} run(s) in the innings.",
        f"Boundary count: {fours} four(s) and {sixes} six(es) recorded.",
        top_bowler_line,
    ]

    settings = get_settings()
    if settings.openrouter_api_key:
        prompt_data = {
            "batting_team": batting_team,
            "innings": innings,
            "runs": last.innings_runs,
            "wickets": last.innings_wickets,
            "overs": overs,
            "run_rate": rr,
            "fours": fours,
            "sixes": sixes,
            "extras": extras,
            "top_batter": {"name": top_batter, "runs": top_batter_runs},
            "bowler_wickets": dict(bowler_wkts),
        }
        llm_raw = await _call_openrouter(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Return STRICT JSON with keys 'summary' (string) and 'highlights' (list of exactly 3 short strings). "
                        "Use ONLY the exact stats provided. Do not invent any number."
                    ),
                },
                {"role": "user", "content": json.dumps(prompt_data)},
            ],
            max_tokens=200,
            use_reasoning=True,
        )
        if llm_raw:
            try:
                parsed = json.loads(llm_raw)
                s = parsed.get("summary")
                h = parsed.get("highlights")
                if isinstance(s, str) and isinstance(h, list) and len(h) == 3:
                    return s.strip(), [str(item).strip() for item in h]
            except json.JSONDecodeError:
                pass

    return summary, highlights

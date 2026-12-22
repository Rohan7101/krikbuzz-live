import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  Ball,
  ChatMessage,
  InningsSummary,
  LeaderboardEntry,
  Match,
  api,
  getWsUrl,
} from "../api/client";

export type WsStatus = "syncing" | "live" | "reconnecting" | "offline";

export interface MatchState {
  match: Match | null;
  balls: Ball[];
  summaries: InningsSummary[];
  leaderboard: LeaderboardEntry[];
  chatMessages: ChatMessage[];
  loading: boolean;
  error: string | null;
  status: WsStatus;
  resetCounter: number;
  refreshSnapshot: () => Promise<void>;
  addChatMessage: (msg: ChatMessage) => void;
}

function chatDedupKey(msg: ChatMessage): string {
  if (typeof msg.id === "number" && msg.id > 0) return `id:${msg.id}`;
  return `fb:${msg.user_id}:${msg.user_name}:${msg.created_at}:${msg.text}`;
}

function mergeChatMessages(existing: ChatMessage[], incoming: ChatMessage[]): ChatMessage[] {
  const map = new Map<string, ChatMessage>();
  for (const m of existing) map.set(chatDedupKey(m), m);
  for (const m of incoming) map.set(chatDedupKey(m), m);
  return Array.from(map.values())
    .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
    .slice(-100);
}

function mergeBallsBySeq(existing: Ball[], incoming: Ball[]): Ball[] {
  const map = new Map<number, Ball>();
  for (const b of existing) map.set(b.seq, b);
  for (const b of incoming) map.set(b.seq, b);
  return Array.from(map.values()).sort((a, b) => a.seq - b.seq);
}

function deriveMatchFromBall(prev: Match | null, ball: Ball): Match | null {
  if (!prev) return prev;
  const battingTeam = ball.innings === 1 ? prev.team_a : prev.team_b;
  const bowlingTeam = ball.innings === 1 ? prev.team_b : prev.team_a;
  return {
    ...prev,
    last_seq: Math.max(prev.last_seq, ball.seq),
    current_innings: ball.innings,
    current_over: ball.over,
    batting_team: battingTeam,
    bowling_team: bowlingTeam,
    score: ball.score_snapshot,
  };
}

/**
 * Single source of truth for live match state.
 * Atomically fetches match snapshot + all balls + leaderboard + chat history
 * on initial load, reconnect, and match_reset, then applies ordered WS updates.
 */
export function useMatchWs(matchId: string): MatchState {
  const [match, setMatch] = useState<Match | null>(null);
  const [balls, setBalls] = useState<Ball[]>([]);
  const [summaries, setSummaries] = useState<InningsSummary[]>([]);
  const [leaderboard, setLeaderboard] = useState<LeaderboardEntry[]>([]);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<WsStatus>("syncing");
  const [resetCounter, setResetCounter] = useState(0);

  const lastSeqRef = useRef<number>(0);
  const currentInningsRef = useRef<number>(1);
  const activeRef = useRef<boolean>(true);

  const syncSnapshot = useCallback(async () => {
    try {
      const [matchesRes, ballsRes, lbRes, chatRes] = await Promise.all([
        api.getMatches(),
        api.getBalls(matchId, 0),
        api.getLeaderboard(matchId),
        api.getChatHistory(matchId, 50).catch(() => [] as ChatMessage[]),
      ]);

      if (!activeRef.current) return;

      const selected = matchesRes.find((m) => m.id === matchId) ?? matchesRes[0] ?? null;
      const sortedBalls = [...ballsRes.balls].sort((a, b) => a.seq - b.seq);
      const newestBall = sortedBalls.length > 0 ? sortedBalls[sortedBalls.length - 1] : null;

      lastSeqRef.current = newestBall ? newestBall.seq : selected?.last_seq ?? 0;

      if (selected) {
        const reconciled = newestBall ? deriveMatchFromBall(selected, newestBall) : selected;
        setMatch(reconciled);
        currentInningsRef.current = reconciled?.current_innings ?? selected.current_innings;
        setSummaries(selected.summaries ?? []);
      } else {
        setMatch(null);
      }

      setBalls(sortedBalls);
      setLeaderboard(lbRes.leaderboard);
      setChatMessages((prev) => mergeChatMessages(prev, chatRes));
      setError(null);
    } catch (err) {
      if (!activeRef.current) return;
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to reach Krikbuzz Live API. Check that the backend is running.");
      }
    } finally {
      if (activeRef.current) setLoading(false);
    }
  }, [matchId]);

  useEffect(() => {
    activeRef.current = true;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let attempts = 0;

    const connectWs = () => {
      if (!activeRef.current) return;
      setStatus(attempts === 0 ? "syncing" : "reconnecting");

      const url = getWsUrl(matchId, lastSeqRef.current);
      ws = new WebSocket(url);

      ws.onopen = () => {
        if (!activeRef.current) return;
        const wasReconnect = attempts > 0;
        attempts = 0;
        setStatus("live");
        if (wasReconnect) {
          void syncSnapshot();
        }
      };

      ws.onmessage = (event) => {
        if (!activeRef.current) return;
        try {
          const data = JSON.parse(event.data as string) as {
            type?: string;
            seq?: number;
            ball?: Ball;
            message?: ChatMessage;
            leaderboard?: LeaderboardEntry[];
            innings?: number;
            summary?: string;
            highlights?: string[];
            created_at?: string;
          };

          if (data.type === "match_reset") {
            lastSeqRef.current = 0;
            currentInningsRef.current = 1;
            setBalls([]);
            setSummaries([]);
            setResetCounter((c) => c + 1);
            void syncSnapshot();
          } else if (data.type === "ball" && data.ball && typeof data.seq === "number") {
            const incomingBall = data.ball;
            // Ignore duplicates/older balls unless match looped to seq 1
            if (incomingBall.seq <= lastSeqRef.current && incomingBall.seq !== 1) {
              return;
            }
            if (incomingBall.seq < lastSeqRef.current) {
              // Loop detected
              lastSeqRef.current = incomingBall.seq;
              setBalls([incomingBall]);
              setSummaries([]);
              void syncSnapshot();
              return;
            }

            const inningsChanged = incomingBall.innings !== currentInningsRef.current;
            lastSeqRef.current = incomingBall.seq;
            currentInningsRef.current = incomingBall.innings;

            setBalls((prev) => mergeBallsBySeq(prev, [incomingBall]));
            setMatch((prev) => deriveMatchFromBall(prev, incomingBall));

            if (inningsChanged) {
              // Fetch authoritative match metadata (target, team swap, summary) immediately.
              void syncSnapshot();
            }
          } else if (data.type === "commentary" && data.ball && typeof data.seq === "number") {
            const incomingBall = data.ball;
            setBalls((prev) => mergeBallsBySeq(prev, [incomingBall]));
            setMatch((prev) => deriveMatchFromBall(prev, incomingBall));
          } else if (data.type === "chat" && data.message) {
            const msg = data.message;
            setChatMessages((prev) => mergeChatMessages(prev, [msg]));
          } else if (data.type === "leaderboard" && Array.isArray(data.leaderboard)) {
            setLeaderboard(data.leaderboard);
          } else if (
            (data.type === "summary" || data.type === "innings_summary") &&
            typeof data.innings === "number" &&
            typeof data.summary === "string"
          ) {
            const summaryObj: InningsSummary = {
              innings: data.innings,
              summary: data.summary,
              highlights: Array.isArray(data.highlights) ? data.highlights : [],
              created_at: data.created_at || new Date().toISOString(),
            };
            setSummaries((prev) => {
              const filtered = prev.filter((s) => s.innings !== summaryObj.innings);
              return [...filtered, summaryObj].sort((a, b) => a.innings - b.innings);
            });
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        if (!activeRef.current) return;
        attempts += 1;
        setStatus("reconnecting");
        const delay = Math.min(1000 * Math.pow(1.4, attempts), 7000);
        reconnectTimer = window.setTimeout(connectWs, delay);
      };

      ws.onerror = () => {
        if (!activeRef.current) return;
        ws?.close();
      };
    };

    void syncSnapshot().then(() => {
      if (activeRef.current) connectWs();
    });

    return () => {
      activeRef.current = false;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (ws) {
        ws.close();
      }
      setStatus("offline");
    };
  }, [matchId, syncSnapshot]);

  const addChatMessage = useCallback((msg: ChatMessage) => {
    setChatMessages((prev) => mergeChatMessages(prev, [msg]));
  }, []);

  // Fallback polling safety net ONLY when WebSocket is disconnected.
  useEffect(() => {
    if (status === "live" || status === "syncing") return;
    const poll = window.setInterval(() => {
      void syncSnapshot();
    }, 4000);
    return () => window.clearInterval(poll);
  }, [status, syncSnapshot]);

  return {
    match,
    balls,
    summaries,
    leaderboard,
    chatMessages,
    loading,
    error,
    status,
    resetCounter,
    refreshSnapshot: syncSnapshot,
    addChatMessage,
  };
}

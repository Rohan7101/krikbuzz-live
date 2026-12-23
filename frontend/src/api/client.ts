export interface User {
  id: number;
  email: string;
  name: string;
  role: "fan" | "admin" | string;
}

export interface AuthResponse {
  token: string;
  user: User;
}

export interface ScoreSnapshot {
  runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  run_rate: number;
}

export interface Ball {
  id: number;
  match_id: string;
  seq: number;
  innings: number;
  over: number;
  ball_in_over: number;
  is_legal: boolean;
  runs_batter: number;
  runs_extras: number;
  extra_type: string | null;
  total_runs: number;
  is_wicket: boolean;
  wicket_type: string | null;
  batter: string;
  bowler: string;
  commentary: string;
  score_snapshot: ScoreSnapshot;
  created_at: string;
}

export interface InningsSummary {
  innings: number;
  summary: string;
  highlights: string[];
  created_at: string;
}

export interface InningsScore {
  innings: number;
  batting_team: string;
  runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  run_rate: number;
}

export interface Match {
  id: string;
  title: string;
  team_a: string;
  team_b: string;
  venue: string;
  overs_per_innings: number;
  status: string;
  current_innings: number;
  current_over: number;
  batting_team: string;
  bowling_team: string;
  last_seq: number;
  target: number | null;
  result_text: string | null;
  score: ScoreSnapshot;
  innings_scores: InningsScore[];
  summaries: InningsSummary[];
}

export interface LeaderboardEntry {
  rank: number;
  user_id: number;
  name: string;
  points: number;
  predictions_count: number;
  exact_hits: number;
}

export interface ChatMessage {
  id: number;
  match_id: string;
  user_id: number;
  user_name: string;
  text: string;
  created_at: string;
}

export interface Prediction {
  id: number;
  match_id: string;
  user_id: number;
  innings: number;
  over: number;
  bucket: "0-5" | "6-10" | "11+";
  actual_runs: number | null;
  actual_bucket: string | null;
  points: number | null;
  scored_at: string | null;
  created_at: string;
}

export class ApiError extends Error {
  status: number;
  fieldErrors: Record<string, string>;

  constructor(status: number, message: string, fieldErrors: Record<string, string> = {}) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

interface ValidationErrorItem {
  loc?: Array<string | number>;
  msg?: string;
  type?: string;
}

function cleanValidationMessage(field: string | null, rawMsg: string): string {
  const msg = rawMsg.replace(/^Value error,\s*/i, "").trim();
  const lower = msg.toLowerCase();

  if (field === "email" && (lower.includes("valid email") || lower.includes("reserved"))) {
    if (lower.includes("reserved") || lower.includes("special-use")) {
      return "Please use a standard email domain (reserved domains like .test are rejected).";
    }
    return "Invalid email format.";
  }

  if (field === "password" && lower.includes("at least")) {
    const match = msg.match(/\d+/);
    return match
      ? `Password must be at least ${match[0]} characters.`
      : "Password is too short.";
  }

  if (field) {
    const label = field.charAt(0).toUpperCase() + field.slice(1).replace(/_/g, " ");
    return lower.startsWith(field.toLowerCase()) ? msg : `${label}: ${msg}`;
  }

  return msg || "Invalid input. Please check your details.";
}

export function normalizeApiError(
  status: number,
  body: unknown
): { message: string; fieldErrors: Record<string, string> } {
  const fallback = `Request failed (${status})`;
  const fieldErrors: Record<string, string> = {};

  if (!body) {
    return { message: fallback, fieldErrors };
  }

  if (typeof body === "string") {
    return { message: body.trim() || fallback, fieldErrors };
  }

  if (typeof body === "object") {
    const record = body as { detail?: unknown; message?: unknown; error?: unknown };
    const detail = record.detail ?? record.message ?? record.error;

    if (typeof detail === "string") {
      return { message: detail.trim() || fallback, fieldErrors };
    }

    if (Array.isArray(detail)) {
      const messages: string[] = [];
      for (const item of detail) {
        if (typeof item === "string") {
          messages.push(item);
        } else if (item && typeof item === "object") {
          const errItem = item as ValidationErrorItem;
          const locParts = Array.isArray(errItem.loc)
            ? errItem.loc.filter((part) => part !== "body" && part !== "query" && part !== "path")
            : [];
          const field = locParts.length > 0 ? String(locParts[locParts.length - 1]) : null;
          const formatted = cleanValidationMessage(field, String(errItem.msg ?? "Invalid value"));
          messages.push(formatted);
          if (field && !fieldErrors[field]) {
            fieldErrors[field] = formatted;
          }
        }
      }
      if (messages.length > 0) {
        return { message: messages.join(" "), fieldErrors };
      }
    }

    if (detail && typeof detail === "object") {
      const nestedMsg = (detail as { msg?: unknown; message?: unknown }).msg ??
        (detail as { msg?: unknown; message?: unknown }).message;
      if (typeof nestedMsg === "string" && nestedMsg.trim()) {
        return { message: nestedMsg.trim(), fieldErrors };
      }
    }
  }

  return { message: fallback, fieldErrors };
}

const RAW_API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) || "http://localhost:8001";
const API_BASE = RAW_API_BASE.trim().replace(/\/+$/, "").replace(/\/api$/i, "");

const RAW_WS_BASE =
  (import.meta.env.VITE_WS_BASE_URL as string | undefined) ||
  (API_BASE.startsWith("http")
    ? API_BASE.replace(/^http/, "ws")
    : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}`);
const WS_BASE = RAW_WS_BASE.trim().replace(/\/+$/, "").replace(/\/ws$/i, "");

export function getWsUrl(matchId: string, since: number): string {
  const params = new URLSearchParams({ matchId, since: String(since) });
  return `${WS_BASE}/ws?${params.toString()}`;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE.replace(/\/$/, "")}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      try {
        payload = await res.text();
      } catch {
        payload = null;
      }
    }
    const { message, fieldErrors } = normalizeApiError(res.status, payload);
    throw new ApiError(res.status, message, fieldErrors);
  }

  return (await res.json()) as T;
}

export const api = {
  health: () => request<{ status: string }>("/api/health"),

  signup: (email: string, password: string, name: string) =>
    request<AuthResponse>("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify({ email, password, name }),
    }),

  login: (email: string, password: string) =>
    request<AuthResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  getMatches: () => request<Match[]>("/api/matches"),

  getBalls: (matchId: string, since = 0) =>
    request<{ balls: Ball[] }>(
      `/api/matches/${encodeURIComponent(matchId)}/balls?since=${since}`
    ),

  getMyPredictions: (matchId: string, token: string) =>
    request<Prediction[]>(
      `/api/matches/${encodeURIComponent(matchId)}/predictions`,
      {},
      token
    ),

  submitPrediction: (
    matchId: string,
    payload: { innings: number; over: number; bucket: "0-5" | "6-10" | "11+" },
    token: string
  ) =>
    request<Prediction>(
      `/api/matches/${encodeURIComponent(matchId)}/predictions`,
      { method: "POST", body: JSON.stringify(payload) },
      token
    ),

  getLeaderboard: (matchId: string) =>
    request<{ match_id: string; leaderboard: LeaderboardEntry[] }>(
      `/api/matches/${encodeURIComponent(matchId)}/leaderboard`
    ),

  getChatHistory: (matchId: string, limit = 50) =>
    request<ChatMessage[]>(
      `/api/matches/${encodeURIComponent(matchId)}/chat?limit=${limit}`
    ),

  postChat: (matchId: string, text: string, token: string) =>
    request<ChatMessage>(
      `/api/matches/${encodeURIComponent(matchId)}/chat`,
      { method: "POST", body: JSON.stringify({ text }) },
      token
    ),

  askMatch: (matchId: string, question: string) =>
    request<{ answer: string }>(`/api/matches/${encodeURIComponent(matchId)}/ask`, {
      method: "POST",
      body: JSON.stringify({ question }),
    }),

  simulateBall: (matchId: string, token: string) =>
    request<Ball>(
      `/api/matches/${encodeURIComponent(matchId)}/simulate`,
      { method: "POST" },
      token
    ),
};

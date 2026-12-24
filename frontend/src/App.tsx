import React, { useEffect, useState } from "react";
import { ApiError, AuthResponse, User, api } from "./api/client";
import { AskMatch } from "./components/AskMatch";
import { AuthModal } from "./components/AuthModal";
import { BallFeed } from "./components/BallFeed";
import { ChatPanel } from "./components/ChatPanel";
import { Leaderboard } from "./components/Leaderboard";
import { PredictionsPanel } from "./components/PredictionsPanel";
import { Scoreboard } from "./components/Scoreboard";
import { WsStatus, useMatchWs } from "./hooks/useMatchWs";

const MATCH_ID = "demo";
const THEME_STORAGE_KEY = "krikbuzz_theme";

type Theme = "dark" | "light";

function getInitialTheme(): Theme {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // ignore storage errors
  }
  return "light";
}

function statusText(status: WsStatus): string {
  switch (status) {
    case "live":
      return "LIVE";
    case "reconnecting":
      return "RECONNECTING";
    case "syncing":
      return "SYNCING";
    default:
      return "OFFLINE";
  }
}

export const App: React.FC = () => {
  // Auth tokens stay strictly in React memory (never localStorage).
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [theme, setTheme] = useState<Theme>(getInitialTheme);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const {
    match,
    balls,
    summaries,
    leaderboard,
    chatMessages,
    loading,
    error,
    status: wsStatus,
    resetCounter,
    refreshSnapshot,
    addChatMessage,
  } = useMatchWs(MATCH_ID);

  const handleAuthSuccess = (auth: AuthResponse) => {
    setToken(auth.token);
    setUser(auth.user);
    setActionError(null);
  };

  const handleLogout = () => {
    setToken(null);
    setUser(null);
  };

  const handleSimulate = async () => {
    if (!token || user?.role !== "admin") return;
    setSimulating(true);
    setActionError(null);
    try {
      await api.simulateBall(MATCH_ID, token);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.message);
      } else {
        setActionError("Could not simulate the next delivery.");
      }
    } finally {
      setSimulating(false);
    }
  };

  const latestBall = balls.length > 0 ? balls[balls.length - 1] : null;
  const displayedError = actionError || error;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-inner">
        <div className="brand-group">
          <div className="brand">
            <span className="brand-dot" aria-hidden="true" />
            <h1>Krikbuzz Live</h1>
          </div>
          <span
            className={`ws-badge ws-${wsStatus} tabular`}
            role="status"
            aria-live="polite"
          >
            <span className="dot" aria-hidden="true" />
            {statusText(wsStatus)}
          </span>
        </div>

          <nav className="topbar-actions" aria-label="Account and display controls">
            <button
              type="button"
              className="theme-btn"
              onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            >
              {theme === "dark" ? (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <circle cx="12" cy="12" r="4" />
                  <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
                </svg>
              ) : (
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
                </svg>
              )}
            </button>

            {user ? (
              <>
                <span className="user-pill">
                  <span>{user.name}</span>
                  <span className="role-tag">{user.role}</span>
                </span>
                <button type="button" className="btn-ghost" onClick={handleLogout}>
                  Sign out
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn-primary btn-sm"
                onClick={() => setAuthModalOpen(true)}
              >
                Sign in
              </button>
            )}
          </nav>
        </div>
      </header>

      <main className="container">
        <div className="status-banner-slot" aria-live="polite">
          {displayedError && (
            <div className="error-banner" role="alert">
              {displayedError}
            </div>
          )}
        </div>

        <Scoreboard
          match={match}
          balls={balls}
          latestBall={latestBall}
          loading={loading}
          isAdmin={user?.role === "admin"}
          onSimulate={() => void handleSimulate()}
          simulating={simulating}
        />

        <div className="main-grid">
          <div className="col-primary">
            <BallFeed
              balls={balls}
              summaries={summaries}
              currentInnings={match?.current_innings ?? 1}
              loading={loading}
            />
            <AskMatch matchId={MATCH_ID} />
          </div>

          <aside className="col-side">
            <PredictionsPanel
              matchId={MATCH_ID}
              match={match}
              token={token}
              resetCounter={resetCounter}
              onRequireAuth={() => setAuthModalOpen(true)}
              onSubmitted={() => void refreshSnapshot()}
            />
            <Leaderboard entries={leaderboard} loading={loading} />
            <ChatPanel
              matchId={MATCH_ID}
              messages={chatMessages}
              token={token}
              currentUserId={user?.id ?? null}
              onRequireAuth={() => setAuthModalOpen(true)}
              onMessageSent={addChatMessage}
            />
          </aside>
        </div>
      </main>

      <AuthModal
        isOpen={authModalOpen}
        onClose={() => setAuthModalOpen(false)}
        onAuthSuccess={handleAuthSuccess}
      />
    </div>
  );
};

export default App;

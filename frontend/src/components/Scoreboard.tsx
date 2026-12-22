import React from "react";
import { Ball, Match } from "../api/client";

interface ScoreboardProps {
  match: Match | null;
  latestBall: Ball | null;
  loading: boolean;
  isAdmin: boolean;
  onSimulate: () => void;
  simulating: boolean;
}

export const Scoreboard: React.FC<ScoreboardProps> = ({
  match,
  latestBall,
  loading,
  isAdmin,
  onSimulate,
  simulating,
}) => {
  if (loading && !match) {
    return (
      <section className="card scoreboard-card" aria-busy="true" aria-label="Loading scoreboard">
        <div className="skeleton skeleton-title" />
        <div className="skeleton skeleton-score" />
      </section>
    );
  }

  if (!match) {
    return (
      <section className="card scoreboard-card" aria-label="Scoreboard empty state">
        <p className="empty-state">No live match found. Waiting for the match feed...</p>
      </section>
    );
  }

  const score = latestBall ? latestBall.score_snapshot : match.score;
  const currentInnings = latestBall ? latestBall.innings : match.current_innings;
  const currentSeq = latestBall ? latestBall.seq : match.last_seq;
  const battingTeam = currentInnings === 1 ? match.team_a : match.team_b;
  const bowlingTeam = currentInnings === 1 ? match.team_b : match.team_a;

  return (
    <section className="card scoreboard-card" aria-label="Live scoreboard">
      <div className="scoreboard-top">
        <div>
          <div className="badge-row">
            <span className="meta-pill">Innings {currentInnings}</span>
            <span className="meta-pill tabular">Seq #{currentSeq}</span>
          </div>
          <h2 className="match-title">{match.title}</h2>
          <p className="venue-text">{match.venue}</p>
        </div>

        {isAdmin && (
          <button
            type="button"
            className="btn-primary btn-sm"
            onClick={onSimulate}
            disabled={simulating}
            aria-label="Simulate next delivery"
          >
            {simulating ? "Bowling..." : "+ Bowl Next Ball"}
          </button>
        )}
      </div>

      <div className="score-hero" aria-live="polite">
        <div>
          <span className="batting-team">{battingTeam}</span>
          <div className="runs-wickets tabular">
            <span className="big-runs">{score.runs}</span>
            <span className="slash">/</span>
            <span className="big-wickets">{score.wickets}</span>
          </div>
        </div>

        <div className="score-metrics">
          <div className="metric-box">
            <span className="metric-label">Overs</span>
            <span className="metric-val tabular">
              {score.overs} / {match.overs_per_innings}.0
            </span>
          </div>
          <div className="metric-box">
            <span className="metric-label">Run Rate</span>
            <span className="metric-val tabular">{score.run_rate.toFixed(2)}</span>
          </div>
          <div className="metric-box">
            <span className="metric-label">Bowling</span>
            <span className="metric-val">{bowlingTeam}</span>
          </div>
          {match.target !== null && currentInnings === 2 && (
            <div className="metric-box highlight-amber">
              <span className="metric-label">Target</span>
              <span className="metric-val tabular">{match.target}</span>
            </div>
          )}
        </div>
      </div>

      {match.result_text && (
        <div className="result-banner" role="status">
          {match.result_text}
        </div>
      )}

      {latestBall && (
        <div className="latest-ticker">
          <span className="ticker-tag tabular">
            {latestBall.over}.{latestBall.ball_in_over}
            {!latestBall.is_legal ? " • EX" : ""}
          </span>
          <span className="ticker-text">{latestBall.commentary}</span>
        </div>
      )}
    </section>
  );
};

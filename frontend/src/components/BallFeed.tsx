import React from "react";
import { Ball, InningsSummary } from "../api/client";

interface BallFeedProps {
  balls: Ball[];
  summaries: InningsSummary[];
  currentInnings: number;
  loading: boolean;
}

function ballBadge(ball: Ball): { label: string; className: string } {
  if (ball.is_wicket) return { label: "W", className: "ball-pill wicket" };
  if (ball.extra_type === "wide")
    return { label: `${ball.total_runs}Wd`, className: "ball-pill extra" };
  if (ball.extra_type === "no_ball")
    return { label: `${ball.total_runs}Nb`, className: "ball-pill extra" };
  if (ball.runs_batter === 6) return { label: "6", className: "ball-pill six" };
  if (ball.runs_batter === 4) return { label: "4", className: "ball-pill four" };
  if (ball.runs_batter === 0) return { label: "0", className: "ball-pill dot-ball" };
  return { label: String(ball.total_runs), className: "ball-pill run" };
}

export const BallFeed: React.FC<BallFeedProps> = ({
  balls,
  summaries,
  currentInnings,
  loading,
}) => {
  // Strictly descending by seq (newest delivery always on top, never truncated behind seq).
  const orderedBalls = [...balls].sort((a, b) => b.seq - a.seq);

  return (
    <section className="card" aria-label="Ball-by-ball commentary">
      <div className="card-header">
        <h3>Ball-by-Ball Commentary</h3>
        <span className="muted-note tabular">
          {orderedBalls.length} deliveries
          {orderedBalls.length > 0 ? ` · latest #${orderedBalls[0].seq}` : ""}
        </span>
      </div>

      {summaries.length > 0 && (
        <div className="summaries-wrap">
          {summaries.map((s) => (
            <details
              key={s.innings}
              className="summary-card"
              open={s.innings >= currentInnings}
            >
              <summary className="summary-toggle">
                <span className="summary-title">Innings {s.innings} AI Summary</span>
                <span className="summary-chevron" aria-hidden="true">
                  ▾
                </span>
              </summary>
              <div className="summary-inner">
                <p className="summary-body">{s.summary}</p>
                <ul className="summary-highlights">
                  {s.highlights.map((h, i) => (
                    <li key={i}>{h}</li>
                  ))}
                </ul>
              </div>
            </details>
          ))}
        </div>
      )}

      <div className="ball-feed-scroll">
        {loading && orderedBalls.length === 0 ? (
          <div className="stack-sm" aria-busy="true">
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
          </div>
        ) : orderedBalls.length === 0 ? (
          <p className="empty-state">Waiting for the first delivery...</p>
        ) : (
          <ul className="ball-list" aria-live="polite" aria-relevant="additions">
            {orderedBalls.map((ball, index) => {
              const badge = ballBadge(ball);
              return (
                <li
                  key={ball.seq}
                  className={index === 0 ? "ball-item is-latest" : "ball-item"}
                >
                  <div className="ball-left">
                    <span className={badge.className} aria-label={`Outcome ${badge.label}`}>
                      {badge.label}
                    </span>
                    <span className="ball-over tabular">
                      {ball.innings}:{ball.over}.{ball.ball_in_over}
                    </span>
                  </div>
                  <div className="ball-content">
                    <div className="ball-meta">
                      <span>
                        {ball.bowler} to {ball.batter}
                      </span>
                      <span className="seq-tag tabular">seq #{ball.seq}</span>
                    </div>
                    <p className="ball-comm">{ball.commentary}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
};

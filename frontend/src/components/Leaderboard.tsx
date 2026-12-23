import React from "react";
import { LeaderboardEntry } from "../api/client";

interface LeaderboardProps {
  entries: LeaderboardEntry[];
  loading: boolean;
}

export const Leaderboard: React.FC<LeaderboardProps> = ({ entries, loading }) => {
  return (
    <section className="card" aria-label="Prediction leaderboard">
      <div className="card-header">
        <h3>Leaderboard</h3>
        <span className="muted-note">Live scoring</span>
      </div>

      {loading && entries.length === 0 ? (
        <div className="stack-sm" aria-busy="true">
          <div className="skeleton skeleton-row" />
          <div className="skeleton skeleton-row" />
        </div>
      ) : entries.length === 0 ? (
        <p className="empty-state">No predictions scored yet. Pick an upcoming over!</p>
      ) : (
        <div className="table-wrap">
          <table className="lb-table">
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">Fan</th>
                <th scope="col" className="num">
                  Exact
                </th>
                <th scope="col" className="num">
                  Pts
                </th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.user_id} className={entry.rank === 1 ? "lb-leader" : undefined}>
                  <td className="tabular">
                    {entry.rank === 1 ? <span className="rank-badge">1</span> : entry.rank}
                  </td>
                  <td>{entry.name}</td>
                  <td className="num tabular">{entry.exact_hits}</td>
                  <td className="num pts-cell tabular">{entry.points}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};

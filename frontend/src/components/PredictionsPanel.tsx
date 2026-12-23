import React, { useEffect, useMemo, useState } from "react";
import { ApiError, Match, Prediction, api } from "../api/client";

interface PredictionsPanelProps {
  matchId: string;
  match: Match | null;
  token: string | null;
  resetCounter: number;
  onRequireAuth: () => void;
  onSubmitted: () => void;
}

const BUCKETS: Array<{ value: "0-5" | "6-10" | "11+"; label: string }> = [
  { value: "0-5", label: "0–5 runs" },
  { value: "6-10", label: "6–10 runs" },
  { value: "11+", label: "11+ runs" },
];

function isOverLocked(match: Match | null, innings: number, over: number): boolean {
  if (!match) return false;
  if (innings < match.current_innings) return true;
  if (innings === match.current_innings && over <= match.current_over && match.last_seq > 0) {
    return true;
  }
  return false;
}

function pickKey(innings: number, over: number): string {
  return `${innings}:${over}`;
}

export const PredictionsPanel: React.FC<PredictionsPanelProps> = ({
  matchId,
  match,
  token,
  resetCounter,
  onRequireAuth,
  onSubmitted,
}) => {
  const maxOvers = match?.overs_per_innings ?? 5;
  const [submittedKeys, setSubmittedKeys] = useState<Set<string>>(() => new Set());
  const [lastPrediction, setLastPrediction] = useState<Prediction | null>(null);
  const [innings, setInnings] = useState<number>(1);
  const [over, setOver] = useState<number>(2);
  const [bucket, setBucket] = useState<"0-5" | "6-10" | "11+">("6-10");
  const [userPicked, setUserPicked] = useState(false);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // Immediately clear stale state when match_reset arrives via WS
  useEffect(() => {
    if (resetCounter > 0) {
      setSubmittedKeys(new Set());
      setLastPrediction(null);
      setMessage(null);
      setUserPicked(false);
      setInnings(1);
      setOver(2);
    }
  }, [resetCounter]);

  // Keep user's submitted predictions strictly synced with the backend for the active cycle
  useEffect(() => {
    let active = true;
    if (!token) {
      setSubmittedKeys(new Set());
      setLastPrediction(null);
      return;
    }

    void api
      .getMyPredictions(matchId, token)
      .then((preds) => {
        if (!active) return;
        const keys = new Set(preds.map((p) => pickKey(p.innings, p.over)));
        setSubmittedKeys(keys);
        setLastPrediction(preds.length > 0 ? preds[preds.length - 1] : null);
      })
      .catch(() => {
        // ignore transient errors; submit handler still enforces server rules
      });

    return () => {
      active = false;
    };
  }, [matchId, token, resetCounter]);

  // Clear stale "already submitted" feedback when transitioning into a new innings
  const activeInnings = match?.current_innings ?? 1;
  useEffect(() => {
    setMessage(null);
    setUserPicked(false);
  }, [activeInnings]);

  // Always default to the active innings and the first over > current_over not yet submitted.
  // Never jump to Innings 2 while the match is still in Innings 1.
  const suggested = useMemo(() => {
    if (!match) return { innings: 1, over: 2 };

    const startOver = match.last_seq === 0 ? 1 : match.current_over + 1;
    for (let ov = startOver; ov <= match.overs_per_innings; ov += 1) {
      if (!submittedKeys.has(pickKey(match.current_innings, ov))) {
        return { innings: match.current_innings, over: ov };
      }
    }
    // All remaining unlocked overs in active innings are already predicted or started.
    return {
      innings: match.current_innings,
      over: Math.min(startOver, match.overs_per_innings),
    };
  }, [match, submittedKeys]);

  const noUnlockedOversLeft = useMemo(() => {
    if (!match) return false;
    if (match.status === "completed") return true;
    const startOver = match.last_seq === 0 ? 1 : match.current_over + 1;
    return startOver > match.overs_per_innings;
  }, [match]);

  useEffect(() => {
    if (!match) return;
    const currentLocked = isOverLocked(match, innings, over);
    const currentAlreadyPredicted = submittedKeys.has(pickKey(innings, over));
    if (!userPicked || currentLocked || currentAlreadyPredicted) {
      setInnings(suggested.innings);
      setOver(suggested.over);
      if (userPicked && (currentLocked || currentAlreadyPredicted)) {
        setUserPicked(false);
      }
    }
  }, [match, suggested.innings, suggested.over, innings, over, userPicked, submittedKeys]);

  const selectedLocked = isOverLocked(match, innings, over);
  const selectedPredicted = submittedKeys.has(pickKey(innings, over));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    if (!token) {
      onRequireAuth();
      return;
    }
    if (selectedLocked) {
      setMessage({ type: "err", text: "Past & active overs are locked." });
      return;
    }
    if (selectedPredicted) {
      setMessage({ type: "err", text: "You already predicted this over." });
      return;
    }

    setLoading(true);
    try {
      const pred = await api.submitPrediction(matchId, { innings, over, bucket }, token);
      setLastPrediction(pred);
      setSubmittedKeys((prev) => {
        const next = new Set(prev);
        next.add(pickKey(pred.innings, pred.over));
        return next;
      });
      setUserPicked(false);
      setMessage({
        type: "ok",
        text: `Locked in: Innings ${pred.innings}, Over ${pred.over} → ${pred.bucket}`,
      });
      onSubmitted();
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409 && err.message.toLowerCase().includes("already submitted")) {
          setSubmittedKeys((prev) => {
            const next = new Set(prev);
            next.add(pickKey(innings, over));
            return next;
          });
        }
        setMessage({ type: "err", text: err.message });
      } else {
        setMessage({ type: "err", text: "Could not submit prediction." });
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="card" aria-label="Over predictions">
      <div className="card-header">
        <h3>Predict Over Runs</h3>
        <span className="muted-note">10 pts exact · 3 pts adjacent</span>
      </div>

      <p className="helper-note">Past &amp; active overs are locked. 1 prediction per over.</p>

      {noUnlockedOversLeft ? (
        <p className="inline-warning" role="status">
          All overs in this innings are locked — waiting for match reset.
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="form-stack">
          <div className="grid-2">
            <label className="field-label">
              <span>Innings</span>
              <select
                value={innings}
                onChange={(e) => {
                  setUserPicked(true);
                  setInnings(Number(e.target.value));
                  setMessage(null);
                }}
                aria-label="Select innings"
              >
                <option value={1} disabled={Boolean(match && match.current_innings > 1)}>
                  Innings 1{match && match.current_innings > 1 ? " (Locked)" : ""}
                </option>
                <option value={2}>Innings 2</option>
              </select>
            </label>

            <label className="field-label">
              <span>Over</span>
              <select
                value={over}
                onChange={(e) => {
                  setUserPicked(true);
                  setOver(Number(e.target.value));
                  setMessage(null);
                }}
                aria-label="Select over"
              >
                {Array.from({ length: maxOvers }, (_, idx) => idx + 1).map((ov) => {
                  const locked = isOverLocked(match, innings, ov);
                  const predicted = submittedKeys.has(pickKey(innings, ov));
                  return (
                    <option key={ov} value={ov} disabled={locked || predicted}>
                      Over {ov}
                      {locked ? " — Locked" : predicted ? " — Predicted" : ""}
                    </option>
                  );
                })}
              </select>
            </label>
          </div>

          <fieldset className="bucket-fieldset">
            <legend className="field-legend">Runs bucket</legend>
            <div className="bucket-row" role="group" aria-label="Predicted runs bucket">
              {BUCKETS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className={bucket === item.value ? "bucket-btn active" : "bucket-btn"}
                  onClick={() => setBucket(item.value)}
                  aria-pressed={bucket === item.value}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </fieldset>

          {message && (
            <p className={message.type === "ok" ? "inline-success" : "inline-error"} role="status">
              {message.text}
            </p>
          )}

          <button
            type="submit"
            className="btn-primary"
            disabled={loading || (Boolean(token) && (selectedLocked || selectedPredicted))}
          >
            {!token
              ? "Sign in to Predict"
              : selectedPredicted
              ? "Predicted (Locked)"
              : selectedLocked
              ? "Over Locked"
              : loading
              ? "Submitting..."
              : `Lock Prediction (${innings === 2 ? "Inn 2 · " : ""}Over ${over})`}
          </button>

          {lastPrediction && (
            <p className="muted-note tabular">
              Last pick: Inn {lastPrediction.innings}, Over {lastPrediction.over} (
              {lastPrediction.bucket})
            </p>
          )}
        </form>
      )}
    </section>
  );
};

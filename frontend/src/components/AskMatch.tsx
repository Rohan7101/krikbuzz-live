import React, { useState } from "react";
import { ApiError, api } from "../api/client";

interface AskMatchProps {
  matchId: string;
}

const SAMPLE_QUESTIONS = [
  "What is the current run rate?",
  "How many fours and sixes?",
  "Who is the top scorer?",
  "What will the weather be tomorrow?",
];

export const AskMatch: React.FC<AskMatchProps> = ({ matchId }) => {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ask = async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed) return;
    setError(null);
    setAnswer(null);
    setLoading(true);
    try {
      const res = await api.askMatch(matchId, trimmed);
      setAnswer(res.answer);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Could not get an answer right now.");
      }
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void ask(question);
  };

  return (
    <section className="card" aria-label="Ask AI about this match">
      <div className="card-header">
        <h3>Ask Match AI</h3>
        <span className="muted-note">DB-grounded only</span>
      </div>

      <div className="chip-row">
        {SAMPLE_QUESTIONS.map((q) => (
          <button
            key={q}
            type="button"
            className="chip-btn"
            onClick={() => {
              setQuestion(q);
              void ask(q);
            }}
          >
            {q}
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit} className="chat-form">
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about score, overs, extras, batters..."
          maxLength={400}
          aria-label="Ask a question about the match"
        />
        <button type="submit" className="btn-primary btn-sm" disabled={loading}>
          {loading ? "..." : "Ask"}
        </button>
      </form>

      {error && (
        <p className="inline-error" role="alert">
          {error}
        </p>
      )}

      {answer && (
        <div className="ai-answer" role="status" aria-live="polite">
          {answer}
        </div>
      )}
    </section>
  );
};

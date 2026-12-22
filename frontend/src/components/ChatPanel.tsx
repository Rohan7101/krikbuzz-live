import React, { useEffect, useRef, useState } from "react";
import { ApiError, ChatMessage, api } from "../api/client";

interface ChatPanelProps {
  matchId: string;
  messages: ChatMessage[];
  token: string | null;
  currentUserId: number | null;
  onRequireAuth: () => void;
  onMessageSent: (msg: ChatMessage) => void;
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

export const ChatPanel: React.FC<ChatPanelProps> = ({
  matchId,
  messages,
  token,
  currentUserId,
  onRequireAuth,
  onMessageSent,
}) => {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const [notice, setNotice] = useState<{ kind: "err" | "mod" | "rl"; text: string } | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [messages.length]);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = window.setTimeout(() => {
      setCooldown((prev) => Math.max(prev - 1, 0));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);
    if (!token) {
      onRequireAuth();
      return;
    }
    if (cooldown > 0) return;

    const trimmed = text.trim();
    if (!trimmed) return;

    setSending(true);
    try {
      const created = await api.postChat(matchId, trimmed, token);
      onMessageSent(created);
      setText("");
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 429) {
          setCooldown(10);
          setNotice({
            kind: "rl",
            text: "Rate limit reached (5 msgs / 10s). Please wait before sending again.",
          });
        } else if (err.status === 422) {
          setNotice({
            kind: "mod",
            text: `Moderation notice: ${err.message}`,
          });
        } else {
          setNotice({ kind: "err", text: err.message });
        }
      } else {
        setNotice({ kind: "err", text: "Failed to send chat message." });
      }
    } finally {
      setSending(false);
    }
  };

  return (
    <section className="card" aria-label="Live fan chat">
      <div className="card-header">
        <h3>Fan Chat</h3>
        <span className="muted-note">5 msgs / 10s · AI moderated</span>
      </div>

      <div ref={listRef} className="chat-list" role="log" aria-live="polite">
        {messages.length === 0 ? (
          <p className="empty-state">No chat messages yet. Say hello!</p>
        ) : (
          messages.map((msg) => {
            const isOwn = currentUserId !== null && msg.user_id === currentUserId;
            return (
              <div key={msg.id} className={isOwn ? "chat-bubble own" : "chat-bubble"}>
                <div className="chat-bubble-meta">
                  <span className="chat-author">{isOwn ? "You" : msg.user_name}</span>
                  <span className="chat-time">{formatTime(msg.created_at)}</span>
                </div>
                <div className="chat-text">{msg.text}</div>
              </div>
            );
          })
        )}
      </div>

      <form onSubmit={handleSubmit} className="chat-form">
        <input
          type="text"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={token ? "Cheer for your team..." : "Sign in to join the chat"}
          maxLength={500}
          aria-label="Chat message"
          disabled={cooldown > 0}
        />
        <button
          type="submit"
          className="btn-primary btn-sm tabular"
          disabled={sending || cooldown > 0}
        >
          {!token
            ? "Sign in"
            : cooldown > 0
            ? `${cooldown}s`
            : sending
            ? "..."
            : "Send"}
        </button>
      </form>

      {notice && (
        <p
          className={notice.kind === "rl" || notice.kind === "mod" ? "inline-warning" : "inline-error"}
          role="alert"
        >
          {notice.text}
          {notice.kind === "rl" && cooldown > 0 ? ` (${cooldown}s)` : ""}
        </p>
      )}
    </section>
  );
};

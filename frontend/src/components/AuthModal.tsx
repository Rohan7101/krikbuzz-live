import React, { useEffect, useState } from "react";
import { ApiError, AuthResponse, api } from "../api/client";

interface AuthModalProps {
  isOpen: boolean;
  onClose: () => void;
  onAuthSuccess: (auth: AuthResponse) => void;
}

export const AuthModal: React.FC<AuthModalProps> = ({ isOpen, onClose, onAuthSuccess }) => {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const resetErrors = () => {
    setError(null);
    setFieldErrors({});
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    resetErrors();
    setLoading(true);
    try {
      const auth =
        mode === "signup"
          ? await api.signup(email.trim(), password, name.trim())
          : await api.login(email.trim(), password);
      onAuthSuccess(auth);
      setName("");
      setEmail("");
      setPassword("");
      setShowPassword(false);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors);
        setError(err.message);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("Unable to authenticate. Please try again.");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
      onClick={onClose}
    >
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 id="auth-modal-title">
            {mode === "login" ? "Sign in to Krikbuzz Live" : "Create Fan Account"}
          </h2>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            aria-label="Close authentication modal"
          >
            ✕
          </button>
        </div>

        <div className="tab-row" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={mode === "login" ? "tab-btn active" : "tab-btn"}
            onClick={() => {
              setMode("login");
              resetErrors();
            }}
          >
            Login
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "signup"}
            className={mode === "signup" ? "tab-btn active" : "tab-btn"}
            onClick={() => {
              setMode("signup");
              resetErrors();
            }}
          >
            Sign up
          </button>
        </div>

        <form onSubmit={handleSubmit} className="form-stack" noValidate>
          {mode === "signup" && (
            <label className="field-label">
              <span>Display name</span>
              <input
                type="text"
                required
                minLength={1}
                maxLength={120}
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  if (fieldErrors.name) {
                    setFieldErrors((prev) => ({ ...prev, name: "" }));
                  }
                }}
                placeholder="e.g. Virat Fan"
                autoComplete="name"
                className={fieldErrors.name ? "field-input has-error" : "field-input"}
                aria-invalid={Boolean(fieldErrors.name)}
              />
              {fieldErrors.name && <span className="field-error-text">{fieldErrors.name}</span>}
            </label>
          )}

          <label className="field-label">
            <span>Email</span>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                if (fieldErrors.email) {
                  setFieldErrors((prev) => ({ ...prev, email: "" }));
                }
              }}
              placeholder="fan@krikbuzz.live"
              autoComplete="email"
              className={fieldErrors.email ? "field-input has-error" : "field-input"}
              aria-invalid={Boolean(fieldErrors.email)}
            />
            {fieldErrors.email && <span className="field-error-text">{fieldErrors.email}</span>}
          </label>

          <label className="field-label">
            <span>Password</span>
            <div className="password-wrap">
              <input
                type={showPassword ? "text" : "password"}
                required
                minLength={mode === "signup" ? 6 : 1}
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  if (fieldErrors.password) {
                    setFieldErrors((prev) => ({ ...prev, password: "" }));
                  }
                }}
                placeholder={mode === "signup" ? "At least 6 characters" : "Your password"}
                autoComplete={mode === "signup" ? "new-password" : "current-password"}
                className={fieldErrors.password ? "field-input has-error" : "field-input"}
                aria-invalid={Boolean(fieldErrors.password)}
              />
              <button
                type="button"
                className="password-toggle"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </div>
            {fieldErrors.password && (
              <span className="field-error-text">{fieldErrors.password}</span>
            )}
          </label>

          {error && Object.keys(fieldErrors).length === 0 && (
            <p className="inline-error" role="alert">
              {error}
            </p>
          )}

          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? "Please wait..." : mode === "login" ? "Login" : "Create Account"}
          </button>

          {import.meta.env.DEV && mode === "login" && (
            <div className="chip-row" aria-label="Local dev demo credentials">
              <button
                type="button"
                className="chip-btn"
                onClick={() => {
                  resetErrors();
                  setEmail("fan@krikbuzz.live");
                  setPassword("FanPass123!");
                }}
              >
                Fill Demo Fan
              </button>
              <button
                type="button"
                className="chip-btn"
                onClick={() => {
                  resetErrors();
                  setEmail("admin@krikbuzz.live");
                  setPassword("AdminPass123!");
                }}
              >
                Fill Demo Admin
              </button>
            </div>
          )}

          <p className="muted-note">
            Signing in is per-session — access tokens stay in memory only and are never saved to localStorage.
          </p>
        </form>
      </div>
    </div>
  );
};

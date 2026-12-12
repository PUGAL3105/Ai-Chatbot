import React, { useEffect, useState } from "react";
import { AskAiLauncher } from "./components/chat/AskAiLauncher";
import { ChatPanel } from "./components/chat/ChatPanel";
import { HostAppShell } from "./components/host/HostAppShell";
import { ApiError, chatApi } from "./services/chatApi";
import type { RouteKey, UserProfile } from "./types/chat";

const TOKEN_STORAGE_KEY = "app_chatbot_jwt";

export function App(): React.ReactElement {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY)
  );
  const [user, setUser] = useState<UserProfile | null>(null);
  const [activeRoute, setActiveRoute] = useState<RouteKey>("dashboard");
  const [isChatOpen, setIsChatOpen] = useState(false);
  const [showLoginModal, setShowLoginModal] = useState(false);
  const [email, setEmail] = useState("user@example.com");
  const [password, setPassword] = useState("DemoPass123!");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [isLoggingIn, setIsLoggingIn] = useState(false);

  useEffect(() => {
    if (!token) {
      setUser(null);
      return;
    }
    chatApi
      .getMe(token)
      .then(setUser)
      .catch(() => {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        setToken(null);
        setUser(null);
      });
  }, [token]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError(null);
    setIsLoggingIn(true);
    try {
      const resp = await chatApi.login(email, password);
      localStorage.setItem(TOKEN_STORAGE_KEY, resp.access_token);
      setToken(resp.access_token);
      setUser(resp.user);
      setShowLoginModal(false);
    } catch (err) {
      setLoginError(err instanceof ApiError ? err.message : "Sign in failed.");
    } finally {
      setIsLoggingIn(false);
    }
  };

  const handleLogout = () => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  };

  return (
    <div className={`app-layout ${isChatOpen ? "chat-open" : ""}`}>
      <HostAppShell
        activeRoute={activeRoute}
        onSelectRoute={setActiveRoute}
        user={user}
        token={token}
        onOpenLogin={() => setShowLoginModal(true)}
        onLogout={handleLogout}
      />

      <AskAiLauncher isOpen={isChatOpen} onClick={() => setIsChatOpen(true)} />

      <ChatPanel
        token={token}
        user={user}
        isOpen={isChatOpen}
        onClose={() => setIsChatOpen(false)}
        onNavigate={(routeKey) => {
          setActiveRoute(routeKey);
          setIsChatOpen(false);
        }}
        onRequireLogin={() => setShowLoginModal(true)}
      />

      {showLoginModal && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Sign in"
        >
          <div className="modal-card">
            <div className="modal-header">
              <h2>Sign in to Application</h2>
              <button
                type="button"
                className="modal-close"
                onClick={() => setShowLoginModal(false)}
                aria-label="Close sign in dialog"
              >
                ×
              </button>
            </div>
            <p className="modal-hint">
              Demo accounts: <code>user@example.com</code> / <code>DemoPass123!</code> or{" "}
              <code>admin@example.com</code> / <code>AdminPass123!</code>
            </p>
            <form onSubmit={handleLogin} className="modal-form">
              <label>
                Email
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </label>
              <label>
                Password
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </label>
              {loginError && <p className="modal-error">{loginError}</p>}
              <button
                type="submit"
                className="host-primary-btn"
                disabled={isLoggingIn}
              >
                {isLoggingIn ? "Signing in..." : "Sign in"}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;

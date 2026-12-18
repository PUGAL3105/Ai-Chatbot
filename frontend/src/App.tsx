import React, { useEffect, useState } from "react";
import { ChatPanel } from "./components/chat/ChatPanel";
import { AppSidebar } from "./components/rescue/AppSidebar";
import { AssistantInfoPanel } from "./components/rescue/AssistantInfoPanel";
import { ChatHistoryPanel } from "./components/rescue/ChatHistoryPanel";
import {
  AboutPanel,
  type ChatPreferences,
  SettingsPanel,
} from "./components/rescue/SettingsAboutPanels";
import { TopNavbar } from "./components/rescue/TopNavbar";
import { ApiError, chatApi } from "./services/chatApi";
import type {
  AppView,
  ChatStatusResponse,
  ConversationSummary,
  FrontendActionPayload,
  FrontendActionType,
  RouteKey,
  UserProfile,
} from "./types/chat";

const TOKEN_STORAGE_KEY = "app_chatbot_jwt";
const PREFS_STORAGE_KEY = "rr_chat_preferences";

const DEFAULT_PREFS: ChatPreferences = {
  theme: "light",
  enterToSend: true,
  showTimestamps: true,
};

export function App(): React.ReactElement {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY)
  );
  const [user, setUser] = useState<UserProfile | null>(null);
  const [activeView, setActiveView] = useState<AppView>("chat_home");
  const [statusInfo, setStatusInfo] = useState<ChatStatusResponse | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(
    null
  );
  const [externalPromptRequest, setExternalPromptRequest] = useState<{
    id: number;
    text: string;
  } | null>(null);

  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  const [isInfoPanelOpen, setIsInfoPanelOpen] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth > 1120 : true
  );

  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth <= 1120) {
        setIsInfoPanelOpen(false);
      }
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);
  const [preferences, setPreferences] = useState<ChatPreferences>(() => {
    try {
      const raw = localStorage.getItem(PREFS_STORAGE_KEY);
      if (raw) return { ...DEFAULT_PREFS, ...JSON.parse(raw) };
    } catch {
      // ignore invalid stored prefs
    }
    return DEFAULT_PREFS;
  });

  const [showLoginModal, setShowLoginModal] = useState(false);
  const [email, setEmail] = useState("user@example.com");
  const [password, setPassword] = useState("DemoPass123!");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [isLoggingIn, setIsLoggingIn] = useState(false);

  useEffect(() => {
    chatApi
      .getStatus()
      .then(setStatusInfo)
      .catch(() =>
        setStatusInfo({
          status: "offline",
          provider_configured: false,
          rag_enabled: false,
          allowed_routes: [],
        })
      );
  }, []);

  useEffect(() => {
    if (!token) {
      setUser(null);
      setConversations([]);
      setActiveConversationId(null);
      return;
    }
    let cancelled = false;
    chatApi
      .getMe(token)
      .then((profile) => {
        if (cancelled) return;
        setUser(profile);
        return chatApi
          .listConversations(token)
          .then((convos) => {
            if (!cancelled) setConversations(convos);
          })
          .catch(() => {
            // Non-blocking
          });
      })
      .catch(() => {
        if (cancelled) return;
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        setToken(null);
        setUser(null);
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const handleUpdatePreferences = (next: ChatPreferences) => {
    setPreferences(next);
    try {
      localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // ignore storage quota errors
    }
  };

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
    setConversations([]);
    setActiveConversationId(null);
  };

  const handleNewChat = () => {
    setActiveConversationId(null);
    setActiveView("chat_home");
  };

  const handleContactSupport = () => {
    setActiveConversationId(null);
    setActiveView("chat_home");
    setExternalPromptRequest({
      id: Date.now(),
      text: "I need to contact support about an issue. Can you help me create a support ticket?",
    });
  };

  const handleNavigateRoute = (routeKey: RouteKey) => {
    if (routeKey === "settings") {
      setActiveView("settings");
    } else if (routeKey === "help_center") {
      setActiveView("about");
    } else {
      setActiveView("chat_home");
    }
  };

  const handleFrontendAction = (payload: FrontendActionPayload) => {
    const allowed: Set<FrontendActionType> = new Set([
      "OPEN_CHAT_HISTORY",
      "OPEN_BOOKINGS",
      "OPEN_VEHICLES",
      "OPEN_PAYMENT_HISTORY",
      "OPEN_PROFILE",
      "OPEN_SETTINGS",
      "OPEN_ABOUT",
    ]);
    if (!allowed.has(payload.action)) return;
    if (payload.action === "OPEN_CHAT_HISTORY") {
      if (token) {
        void chatApi
          .listConversations(token)
          .then(setConversations)
          .catch(() => {});
      }
      setActiveView("chat_history");
    } else if (payload.action === "OPEN_SETTINGS") {
      setActiveView("settings");
    } else if (payload.action === "OPEN_ABOUT") {
      setActiveView("about");
    } else if (payload.action === "OPEN_PROFILE") {
      setActiveView("settings");
    } else {
      setActiveView("chat_home");
    }
  };

  const handleRenameConversation = async (id: string, title: string) => {
    if (!token) return;
    const updated = await chatApi.renameConversation(token, id, title);
    setConversations((prev) => prev.map((c) => (c.id === id ? updated : c)));
  };

  const handleDeleteConversation = async (id: string) => {
    if (!token) return;
    await chatApi.deleteConversation(token, id);
    if (activeConversationId === id) {
      setActiveConversationId(null);
    }
    const refreshed = await chatApi.listConversations(token);
    setConversations(refreshed);
  };

  return (
    <div
      className={`rr-app-shell theme-${preferences.theme} ${
        isSidebarCollapsed ? "sidebar-collapsed" : ""
      }`}
    >
      <AppSidebar
        activeView={activeView}
        onSelectView={setActiveView}
        onContactSupport={handleContactSupport}
        isCollapsed={isSidebarCollapsed}
        onToggleCollapse={() => setIsSidebarCollapsed((prev) => !prev)}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
      />

      <div className="rr-center-column">
        <TopNavbar
          status={statusInfo?.status ?? "online"}
          user={user}
          onOpenMobileMenu={() => setIsMobileSidebarOpen(true)}
          onToggleInfoPanel={() => setIsInfoPanelOpen((prev) => !prev)}
          isInfoPanelOpen={isInfoPanelOpen}
          onOpenLogin={() => setShowLoginModal(true)}
          onLogout={handleLogout}
          onNewChat={handleNewChat}
        />

        <main className="rr-workspace-body">
          {activeView === "chat_home" && (
            <ChatPanel
              token={token}
              user={user}
              isOpen={true}
              enterToSend={preferences.enterToSend}
              showTimestamps={preferences.showTimestamps}
              activeConversationId={activeConversationId}
              onActiveConversationChange={setActiveConversationId}
              onConversationsRefresh={setConversations}
              externalPromptRequest={externalPromptRequest}
              onNavigate={handleNavigateRoute}
              onFrontendAction={handleFrontendAction}
              onRequireLogin={() => setShowLoginModal(true)}
            />
          )}

          {activeView === "chat_history" && (
            <ChatHistoryPanel
              conversations={conversations}
              activeConversationId={activeConversationId}
              isAuthenticated={Boolean(token)}
              onSelectConversation={(id) => {
                setActiveConversationId(id);
                setActiveView("chat_home");
              }}
              onNewChat={handleNewChat}
              onRenameConversation={handleRenameConversation}
              onDeleteConversation={handleDeleteConversation}
              onRequireLogin={() => setShowLoginModal(true)}
            />
          )}

          {activeView === "settings" && (
            <SettingsPanel
              token={token}
              user={user}
              statusInfo={statusInfo}
              preferences={preferences}
              onUpdatePreferences={handleUpdatePreferences}
              onRequireLogin={() => setShowLoginModal(true)}
            />
          )}

          {activeView === "about" && <AboutPanel />}
        </main>
      </div>

      <AssistantInfoPanel
        isOpen={isInfoPanelOpen}
        onClose={() => setIsInfoPanelOpen(false)}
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
              <h2>Sign in to Road Rescue AI</h2>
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
              Demo accounts: <code>user@example.com</code> /{" "}
              <code>DemoPass123!</code> or <code>admin@example.com</code> /{" "}
              <code>AdminPass123!</code>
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
                className="rr-btn-primary rr-full-width"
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

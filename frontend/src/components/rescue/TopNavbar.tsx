import React, { useState } from "react";
import type { UserProfile } from "../../types/chat";

interface TopNavbarProps {
  status: "online" | "degraded" | "offline";
  user: UserProfile | null;
  onOpenMobileMenu: () => void;
  onToggleInfoPanel: () => void;
  isInfoPanelOpen: boolean;
  onOpenLogin: () => void;
  onLogout: () => void;
  onNewChat: () => void;
}

const STATUS_LABELS: Record<TopNavbarProps["status"], string> = {
  online: "Online",
  degraded: "Limited",
  offline: "Offline",
};

export const TopNavbar: React.FC<TopNavbarProps> = ({
  status,
  user,
  onOpenMobileMenu,
  onToggleInfoPanel,
  isInfoPanelOpen,
  onOpenLogin,
  onLogout,
  onNewChat,
}) => {
  const [menuOpen, setMenuOpen] = useState(false);

  const initials = user?.full_name
    ? user.full_name
        .split(" ")
        .map((p) => p[0])
        .slice(0, 2)
        .join("")
        .toUpperCase()
    : "JD";

  return (
    <header className="rr-topbar">
      <div className="rr-topbar-left">
        <button
          type="button"
          className="rr-icon-btn rr-mobile-menu-btn"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
        >
          ☰
        </button>
        <span className="rr-topbar-sparkle" aria-hidden="true">
          ✦
        </span>
        <h1 className="rr-topbar-title">Road Rescue AI Assistant</h1>
        <span className={`rr-status-pill status-${status}`}>
          <span className="rr-status-dot" aria-hidden="true" />
          {STATUS_LABELS[status]}
        </span>
      </div>

      <div className="rr-topbar-actions">
        <button
          type="button"
          className="rr-btn-outline rr-new-chat-btn"
          onClick={onNewChat}
          aria-label="New chat"
        >
          + New Chat
        </button>

        <button
          type="button"
          className={`rr-icon-btn ${isInfoPanelOpen ? "active" : ""}`}
          onClick={onToggleInfoPanel}
          aria-label={isInfoPanelOpen ? "Hide assistant info" : "Show assistant info"}
          title="Assistant Info"
        >
          ⓘ
        </button>

        <div className="rr-profile-wrapper">
          {user ? (
            <>
              <button
                type="button"
                className="rr-profile-trigger"
                onClick={() => setMenuOpen((prev) => !prev)}
                aria-expanded={menuOpen}
                aria-haspopup="menu"
              >
                <span className="rr-avatar" aria-hidden="true">
                  {initials}
                </span>
                <span className="rr-profile-name">{user.full_name}</span>
                <span className="rr-profile-caret" aria-hidden="true">
                  ⌄
                </span>
              </button>
              {menuOpen && (
                <div className="rr-profile-dropdown" role="menu">
                  <div className="rr-dropdown-header">
                    <strong>{user.full_name}</strong>
                    <span>
                      {user.email} · {user.roles.join(", ")}
                    </span>
                  </div>
                  <button
                    type="button"
                    role="menuitem"
                    className="rr-dropdown-item"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenLogin();
                    }}
                  >
                    Switch Account
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="rr-dropdown-item danger"
                    onClick={() => {
                      setMenuOpen(false);
                      onLogout();
                    }}
                  >
                    Sign out
                  </button>
                </div>
              )}
            </>
          ) : (
            <button
              type="button"
              className="rr-btn-primary"
              onClick={onOpenLogin}
            >
              Sign in
            </button>
          )}
        </div>
      </div>
    </header>
  );
};

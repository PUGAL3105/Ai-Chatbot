import React from "react";
import type { AppView } from "../../types/chat";
import { RoadRescueLogo, SidebarRoadGraphic } from "./BrandIcons";

interface AppSidebarProps {
  activeView: AppView;
  onSelectView: (view: AppView) => void;
  onContactSupport: () => void;
  isCollapsed: boolean;
  onToggleCollapse: () => void;
  isMobileOpen: boolean;
  onCloseMobile: () => void;
}

const NAV_ITEMS: { key: AppView; label: string; icon: string }[] = [
  { key: "chat_home", label: "Chat Home", icon: "💬" },
  { key: "chat_history", label: "Chat History", icon: "🕘" },
  { key: "settings", label: "Settings", icon: "⚙️" },
  { key: "about", label: "About", icon: "ℹ️" },
];

export const AppSidebar: React.FC<AppSidebarProps> = ({
  activeView,
  onSelectView,
  onContactSupport,
  isCollapsed,
  onToggleCollapse,
  isMobileOpen,
  onCloseMobile,
}) => {
  const handleNavClick = (view: AppView) => {
    onSelectView(view);
    onCloseMobile();
  };

  return (
    <>
      {isMobileOpen && (
        <div
          className="rr-sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        className={`rr-sidebar ${isCollapsed ? "collapsed" : ""} ${
          isMobileOpen ? "mobile-open" : ""
        }`}
        aria-label="Road Rescue navigation"
      >
        <div className="rr-sidebar-header">
          <div className="rr-brand-centered">
            <RoadRescueLogo size={isCollapsed ? 32 : 52} />
            {!isCollapsed && (
              <>
                <span className="rr-brand-name">Road Rescue</span>
                <span className="rr-brand-tagline">Get Help. Stay Moving.</span>
              </>
            )}
          </div>
          <button
            type="button"
            className="rr-sidebar-collapse-btn"
            onClick={onToggleCollapse}
            aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {isCollapsed ? "»" : "«"}
          </button>
        </div>

        <nav className="rr-nav" aria-label="Main sections">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`rr-nav-item ${activeView === item.key ? "active" : ""}`}
              onClick={() => handleNavClick(item.key)}
              title={item.label}
              aria-current={activeView === item.key ? "page" : undefined}
            >
              <span className="rr-nav-icon" aria-hidden="true">
                {item.icon}
              </span>
              {!isCollapsed && <span className="rr-nav-label">{item.label}</span>}
            </button>
          ))}
        </nav>

        <div className="rr-sidebar-support">
          {!isCollapsed ? (
            <div className="rr-support-card">
              <div className="rr-support-icon" aria-hidden="true">
                🎧
              </div>
              <h4>Need Help?</h4>
              <p>Our support team is available 24/7</p>
              <button
                type="button"
                className="rr-support-btn"
                onClick={() => {
                  onContactSupport();
                  onCloseMobile();
                }}
              >
                Contact Support ↗
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="rr-nav-item"
              onClick={() => {
                onContactSupport();
                onCloseMobile();
              }}
              title="Need Help / Contact Support"
              aria-label="Contact Support"
            >
              <span className="rr-nav-icon" aria-hidden="true">
                🎧
              </span>
            </button>
          )}
        </div>

        {!isCollapsed && (
          <div className="rr-sidebar-road">
            <SidebarRoadGraphic />
          </div>
        )}
      </aside>
    </>
  );
};

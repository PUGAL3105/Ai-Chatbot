import React from "react";

interface ChatHeaderProps {
  title: string;
  status: "online" | "degraded" | "offline";
  isTyping: boolean;
  showBackButton: boolean;
  onBackToList: () => void;
  onNewConversation: () => void;
  onClearConversation: () => void;
  canClear: boolean;
  onClose: () => void;
}

export const ChatHeader: React.FC<ChatHeaderProps> = ({
  title,
  status,
  isTyping,
  showBackButton,
  onBackToList,
  onNewConversation,
  onClearConversation,
  canClear,
  onClose,
}) => {
  const statusLabel = isTyping
    ? "typing..."
    : status === "online"
      ? "Online"
      : status === "degraded"
        ? "Limited"
        : "Offline";

  return (
    <header className="wa-chat-header">
      <div className="wa-header-left">
        {showBackButton && (
          <button
            type="button"
            className="wa-back-btn"
            onClick={onBackToList}
            aria-label="Back to conversations"
            title="Back to conversations"
          >
            ←
          </button>
        )}
        <div className="wa-avatar wa-avatar-assistant" aria-hidden="true">
          AI
        </div>
        <div className="wa-header-info">
          <div className="wa-header-title">{title}</div>
          <div className="wa-status-row" aria-live="polite">
            <span
              className={`wa-status-dot wa-status-${isTyping ? "online" : status}`}
              aria-hidden="true"
            />
            <span className="wa-status-text">{statusLabel}</span>
          </div>
        </div>
      </div>

      <div className="wa-header-actions">
        <button
          type="button"
          className="wa-header-btn"
          onClick={onNewConversation}
          aria-label="New chat"
          title="New chat"
        >
          New
        </button>
        {canClear && (
          <button
            type="button"
            className="wa-header-btn"
            onClick={onClearConversation}
            aria-label="Clear conversation"
            title="Clear conversation"
          >
            Clear
          </button>
        )}
        <button
          type="button"
          className="wa-header-btn wa-close-btn"
          onClick={onClose}
          aria-label="Close assistant panel"
          title="Return to portal"
        >
          ×
        </button>
      </div>
    </header>
  );
};

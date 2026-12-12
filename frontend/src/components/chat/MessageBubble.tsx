import React, { useState } from "react";
import type { ChatMessage, RouteKey } from "../../types/chat";
import { SafeMarkdownText } from "../../utils/sanitize";
import { ActionPreviewCard } from "./ActionPreviewCard";
import { SourceCitations } from "./SourceCitations";

interface MessageBubbleProps {
  message: ChatMessage;
  allowedRouteKeys: Set<string>;
  onNavigate: (routeKey: RouteKey) => void;
  onFeedback: (messageId: string, feedback: "helpful" | "not_helpful") => void;
  onConfirmAction: (actionId: string, confirm: boolean) => void;
  confirmingActionId: string | null;
}

function formatMessageTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const MessageBubble: React.FC<MessageBubbleProps> = ({
  message,
  allowedRouteKeys,
  onNavigate,
  onFeedback,
  onConfirmAction,
  confirmingActionId,
}) => {
  const [copied, setCopied] = useState(false);
  const isUser = message.role === "user";

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable in restricted contexts
    }
  };

  const nav = message.suggested_navigation;
  const canNavigate = nav && allowedRouteKeys.has(nav.route_key);
  const timeText = formatMessageTime(message.created_at);

  return (
    <article
      className={`wa-message-row ${isUser ? "wa-row-user" : "wa-row-assistant"}`}
      aria-label={isUser ? "Your message" : "Assistant response"}
    >
      <div className={`wa-bubble ${isUser ? "wa-bubble-user" : "wa-bubble-assistant"}`}>
        {isUser ? (
          <p className="chat-user-text">{message.content}</p>
        ) : (
          <SafeMarkdownText content={message.content} />
        )}

        {!isUser && message.sources.length > 0 && (
          <SourceCitations sources={message.sources} />
        )}

        {!isUser && canNavigate && (
          <div className="chat-nav-action">
            <button
              type="button"
              className="chat-nav-btn"
              onClick={() => onNavigate(nav.route_key as RouteKey)}
            >
              {nav.label}
            </button>
          </div>
        )}

        {!isUser && message.pending_action && (
          <ActionPreviewCard
            action={message.pending_action}
            resultMessage={message.actionResultMessage}
            isSubmitting={confirmingActionId === message.pending_action.action_id}
            onConfirm={onConfirmAction}
          />
        )}

        <div className="wa-bubble-footer">
          <span className="wa-timestamp">{timeText}</span>
          {isUser && (
            <span
              className={`wa-delivery-tick ${
                message.clientStatus === "error" ? "error" : ""
              }`}
              aria-label={
                message.clientStatus === "sending"
                  ? "Sending"
                  : message.clientStatus === "error"
                    ? "Failed"
                    : "Sent"
              }
            >
              {message.clientStatus === "sending"
                ? "✓"
                : message.clientStatus === "error"
                  ? "!"
                  : "✓✓"}
            </span>
          )}
        </div>
      </div>

      {!isUser && (
        <div className="wa-message-actions">
          <div className="chat-feedback-group" role="group" aria-label="Response feedback">
            <span className="chat-feedback-label">Helpful?</span>
            <button
              type="button"
              className={`chat-feedback-btn ${
                message.feedback === "helpful" ? "selected" : ""
              }`}
              onClick={() => onFeedback(message.id, "helpful")}
              aria-pressed={message.feedback === "helpful"}
            >
              Yes
            </button>
            <button
              type="button"
              className={`chat-feedback-btn ${
                message.feedback === "not_helpful" ? "selected" : ""
              }`}
              onClick={() => onFeedback(message.id, "not_helpful")}
              aria-pressed={message.feedback === "not_helpful"}
            >
              No
            </button>
          </div>

          <button
            type="button"
            className="chat-copy-btn"
            onClick={handleCopy}
            aria-label="Copy response"
          >
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
      )}
    </article>
  );
};

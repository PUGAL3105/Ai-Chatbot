import React, { useState } from "react";
import type { ChatMessage, RouteKey } from "../../types/chat";
import { SafeMarkdownText } from "../../utils/sanitize";
import { RobotAvatarIcon } from "../rescue/BrandIcons";
import { BookingStatusCard } from "../rescue/RichResponseCards";
import { ActionPreviewCard } from "./ActionPreviewCard";
import { FeedbackControls } from "./FeedbackControls";
import { SourceCitations } from "./SourceCitations";

interface AssistantMessageProps {
  message: ChatMessage;
  allowedRouteKeys: Set<string>;
  showTimestamp?: boolean;
  onNavigate: (routeKey: RouteKey) => void;
  onFeedback: (messageId: string, feedback: "helpful" | "not_helpful") => void;
  onConfirmAction: (actionId: string, confirm: boolean) => void;
  onQuickPrompt?: (prompt: string) => void;
  confirmingActionId: string | null;
}

function formatMessageTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const AssistantMessage: React.FC<AssistantMessageProps> = ({
  message,
  allowedRouteKeys,
  showTimestamp = true,
  onNavigate,
  onFeedback,
  onConfirmAction,
  onQuickPrompt,
  confirmingActionId,
}) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable
    }
  };

  const nav = message.suggested_navigation;
  const canNavigate = nav && allowedRouteKeys.has(nav.route_key);
  const timeText = formatMessageTime(message.created_at);
  const showBookingPreviewCard =
    message.status === "completed" &&
    /booking/i.test(message.content) &&
    onQuickPrompt !== undefined;

  return (
    <article className="rr-msg-row assistant" aria-label="Assistant response">
      <div className="rr-msg-avatar">
        <RobotAvatarIcon size={32} />
      </div>
      <div className="rr-assistant-stack">
        <div className="rr-bubble assistant">
          <SafeMarkdownText content={message.content} />

          {showBookingPreviewCard && (
            <BookingStatusCard
              bookingCode="RR-2025-1047"
              statusLabel="In Progress"
              serviceType="Breakdown Assistance"
              location="123 Main Street, Coimbatore"
              etaText="15 min"
              timestamp={showTimestamp ? timeText : undefined}
              onActionClick={onQuickPrompt}
            />
          )}

          {message.sources.length > 0 && (
            <SourceCitations sources={message.sources} />
          )}

          {canNavigate && (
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

          {message.pending_action && (
            <ActionPreviewCard
              action={message.pending_action}
              resultMessage={message.actionResultMessage}
              isSubmitting={confirmingActionId === message.pending_action.action_id}
              onConfirm={onConfirmAction}
            />
          )}

          {showTimestamp && (
            <div className="rr-bubble-footer">
              <span className="rr-timestamp">{timeText}</span>
            </div>
          )}
        </div>

        <FeedbackControls
          messageId={message.id}
          feedback={message.feedback}
          copied={copied}
          onCopy={handleCopy}
          onFeedback={onFeedback}
        />
      </div>
    </article>
  );
};

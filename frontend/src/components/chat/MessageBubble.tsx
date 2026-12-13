import React from "react";
import type { ChatMessage, RouteKey } from "../../types/chat";
import { AssistantMessage } from "./AssistantMessage";
import { UserMessage } from "./UserMessage";

interface MessageBubbleProps {
  message: ChatMessage;
  userInitials?: string;
  allowedRouteKeys: Set<string>;
  showTimestamp?: boolean;
  onNavigate: (routeKey: RouteKey) => void;
  onFeedback: (messageId: string, feedback: "helpful" | "not_helpful") => void;
  onConfirmAction: (actionId: string, confirm: boolean) => void;
  onQuickPrompt?: (prompt: string) => void;
  confirmingActionId: string | null;
}

export const MessageBubble: React.FC<MessageBubbleProps> = ({
  message,
  userInitials = "JD",
  allowedRouteKeys,
  showTimestamp = true,
  onNavigate,
  onFeedback,
  onConfirmAction,
  onQuickPrompt,
  confirmingActionId,
}) => {
  if (message.role === "user") {
    return (
      <UserMessage
        message={message}
        userInitials={userInitials}
        showTimestamp={showTimestamp}
      />
    );
  }
  return (
    <AssistantMessage
      message={message}
      allowedRouteKeys={allowedRouteKeys}
      showTimestamp={showTimestamp}
      onNavigate={onNavigate}
      onFeedback={onFeedback}
      onConfirmAction={onConfirmAction}
      onQuickPrompt={onQuickPrompt}
      confirmingActionId={confirmingActionId}
    />
  );
};

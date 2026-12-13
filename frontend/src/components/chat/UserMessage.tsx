import React from "react";
import type { ChatMessage } from "../../types/chat";

interface UserMessageProps {
  message: ChatMessage;
  userInitials?: string;
  showTimestamp?: boolean;
}

function formatMessageTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const UserMessage: React.FC<UserMessageProps> = ({
  message,
  userInitials = "JD",
  showTimestamp = true,
}) => {
  const timeText = formatMessageTime(message.created_at);

  return (
    <article className="rr-msg-row user" aria-label="Your message">
      <div className="rr-bubble user">
        <p className="rr-user-text">{message.content}</p>
        <div className="rr-bubble-footer">
          {showTimestamp && <span className="rr-timestamp">{timeText}</span>}
          <span
            className={`rr-delivery-tick ${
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
        </div>
      </div>
      <span className="rr-user-msg-avatar" aria-hidden="true">
        {userInitials}
      </span>
    </article>
  );
};

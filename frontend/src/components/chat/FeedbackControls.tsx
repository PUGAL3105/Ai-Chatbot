import React from "react";

interface FeedbackControlsProps {
  messageId: string;
  feedback?: "helpful" | "not_helpful" | null;
  copied: boolean;
  onCopy: () => void;
  onFeedback: (messageId: string, feedback: "helpful" | "not_helpful") => void;
}

export const FeedbackControls: React.FC<FeedbackControlsProps> = ({
  messageId,
  feedback,
  copied,
  onCopy,
  onFeedback,
}) => (
  <div className="rr-message-actions">
    <div className="rr-feedback-group" role="group" aria-label="Response feedback">
      <span className="rr-feedback-label">Helpful?</span>
      <button
        type="button"
        className={`rr-action-chip ${feedback === "helpful" ? "selected" : ""}`}
        onClick={() => onFeedback(messageId, "helpful")}
        aria-pressed={feedback === "helpful"}
      >
        👍 Yes
      </button>
      <button
        type="button"
        className={`rr-action-chip ${feedback === "not_helpful" ? "selected" : ""}`}
        onClick={() => onFeedback(messageId, "not_helpful")}
        aria-pressed={feedback === "not_helpful"}
      >
        👎 No
      </button>
    </div>
    <button
      type="button"
      className="rr-action-chip"
      onClick={onCopy}
      aria-label="Copy response"
    >
      {copied ? "Copied ✓" : "Copy"}
    </button>
  </div>
);

import React from "react";
import type { PendingAction } from "../../types/chat";

interface ActionPreviewCardProps {
  action: PendingAction;
  resultMessage?: string | null;
  isSubmitting: boolean;
  onConfirm: (actionId: string, confirm: boolean) => void;
}

export const ActionPreviewCard: React.FC<ActionPreviewCardProps> = ({
  action,
  resultMessage,
  isSubmitting,
  onConfirm,
}) => {
  const isPending = action.status === "pending";

  return (
    <div className="chat-action-card" role="region" aria-label="Confirm this action">
      <div className="chat-action-heading">
        {isPending ? "Confirm this action" : `Action ${action.status}`}
      </div>
      <div className="chat-action-box">
        <div className="chat-action-title">{action.title}</div>
        <div className="chat-action-summary">Summary: {action.summary}</div>
      </div>

      {isPending ? (
        <div className="chat-action-buttons">
          <button
            type="button"
            className="chat-btn-confirm"
            disabled={isSubmitting}
            onClick={() => onConfirm(action.action_id, true)}
          >
            {isSubmitting ? "Working..." : "Confirm"}
          </button>
          <button
            type="button"
            className="chat-btn-cancel"
            disabled={isSubmitting}
            onClick={() => onConfirm(action.action_id, false)}
          >
            Cancel
          </button>
        </div>
      ) : (
        <div className={`chat-action-outcome chat-outcome-${action.status}`}>
          {resultMessage || `Status: ${action.status}`}
        </div>
      )}
    </div>
  );
};

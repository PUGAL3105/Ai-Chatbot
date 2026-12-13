import React from "react";
import { RobotAvatarIcon } from "../rescue/BrandIcons";

export const LoadingIndicator: React.FC<{
  label?: string;
  onStop?: () => void;
}> = ({ label = "Road Rescue Assistant is thinking...", onStop }) => (
  <div className="rr-msg-row assistant" aria-live="polite">
    <div className="rr-msg-avatar">
      <RobotAvatarIcon size={32} />
    </div>
    <div className="rr-bubble assistant rr-typing-bubble">
      <span className="rr-typing-dots" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      <span className="rr-typing-text">{label}</span>
      {onStop && (
        <button
          type="button"
          className="rr-stop-inline-btn"
          onClick={onStop}
          aria-label="Stop generating"
        >
          Stop
        </button>
      )}
    </div>
  </div>
);

export const EmptyState: React.FC<{
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}> = ({ title, description, actionLabel, onAction }) => (
  <div className="rr-empty-state">
    <h3>{title}</h3>
    <p>{description}</p>
    {actionLabel && onAction && (
      <button type="button" className="rr-btn-primary" onClick={onAction}>
        {actionLabel}
      </button>
    )}
  </div>
);

export const ErrorState: React.FC<{
  message: string;
  onRetry?: () => void;
  onDismiss?: () => void;
}> = ({ message, onRetry, onDismiss }) => (
  <div className="rr-error-banner" role="alert">
    <span>{message}</span>
    <div className="rr-error-actions">
      {onRetry && (
        <button type="button" className="rr-retry-btn" onClick={onRetry}>
          Retry
        </button>
      )}
      {onDismiss && (
        <button
          type="button"
          className="rr-btn-ghost"
          onClick={onDismiss}
          aria-label="Dismiss error"
        >
          ×
        </button>
      )}
    </div>
  </div>
);

import React from "react";

interface AskAiLauncherProps {
  isOpen: boolean;
  onClick: () => void;
}

export const AskAiLauncher: React.FC<AskAiLauncherProps> = ({ isOpen, onClick }) => {
  if (isOpen) {
    return null;
  }

  return (
    <button
      type="button"
      className="ask-ai-launcher"
      onClick={onClick}
      aria-label="Open AI Assistant"
    >
      <span className="ask-ai-badge">AI</span>
      <span className="ask-ai-label">Ask AI</span>
    </button>
  );
};

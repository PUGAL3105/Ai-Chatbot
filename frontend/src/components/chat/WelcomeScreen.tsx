import React from "react";

interface WelcomeScreenProps {
  onSelectPrompt: (prompt: string) => void;
  disabled?: boolean;
}

const SUGGESTED_PROMPTS = [
  {
    label: "Help with the app",
    query: "How do I use the main features of this application?",
  },
  {
    label: "Find a feature",
    query: "Where can I find and download my report?",
  },
  {
    label: "Understand a status",
    query: "How do I submit a service request and what do the statuses mean?",
  },
  {
    label: "Contact support",
    query: "I am unable to download my report, can you create a support ticket?",
  },
];

export const WelcomeScreen: React.FC<WelcomeScreenProps> = ({
  onSelectPrompt,
  disabled = false,
}) => {
  return (
    <section className="chat-welcome" aria-label="Welcome to AI Assistant">
      <h2 className="chat-welcome-title">Welcome to AI Assistant</h2>
      <p className="chat-welcome-subtitle">How can I help you today?</p>
      <div className="chat-prompt-grid">
        {SUGGESTED_PROMPTS.map((item) => (
          <button
            key={item.label}
            type="button"
            className="chat-prompt-chip"
            disabled={disabled}
            onClick={() => onSelectPrompt(item.query)}
          >
            {item.label}
          </button>
        ))}
      </div>
    </section>
  );
};

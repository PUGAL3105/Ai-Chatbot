import React from "react";

export interface QuickQuestionItem {
  id: string;
  label: string;
  prompt: string;
  icon: string;
}

export const QUICK_QUESTIONS: QuickQuestionItem[] = [
  {
    id: "booking_status",
    label: "Check Booking Status",
    prompt: "How can I check my roadside assistance booking status?",
    icon: "🚗",
  },
  {
    id: "request_assistance",
    label: "Request Roadside Assistance",
    prompt: "I need roadside assistance. What details do you need to help me?",
    icon: "🚚",
  },
  {
    id: "service_areas",
    label: "View Service Areas",
    prompt: "Where are Road Rescue service areas and coverage hours available?",
    icon: "📍",
  },
  {
    id: "help_account",
    label: "Help with My Account",
    prompt: "Help me manage my account settings and view my requests.",
    icon: "📄",
  },
];

interface QuickQuestionButtonsProps {
  onSelectPrompt: (prompt: string) => void;
  disabled?: boolean;
}

export const QuickQuestionButtons: React.FC<QuickQuestionButtonsProps> = ({
  onSelectPrompt,
  disabled = false,
}) => {
  return (
    <div className="rr-quick-row" role="group" aria-label="Quick questions">
      {QUICK_QUESTIONS.map((item) => (
        <button
          key={item.id}
          type="button"
          className="rr-quick-pill"
          onClick={() => onSelectPrompt(item.prompt)}
          disabled={disabled}
        >
          <span className="rr-quick-pill-icon" aria-hidden="true">
            {item.icon}
          </span>
          <span>{item.label}</span>
        </button>
      ))}
    </div>
  );
};

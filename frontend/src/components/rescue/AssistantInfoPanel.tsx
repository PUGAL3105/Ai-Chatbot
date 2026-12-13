import React, { useState } from "react";
import { MapPinCarIllustration } from "./BrandIcons";
import { BookingStatusCard, ProgressTracker } from "./RichResponseCards";

interface AssistantInfoPanelProps {
  isOpen: boolean;
  onClose: () => void;
}

const HELP_ITEMS = [
  "Check booking status",
  "Request assistance",
  "Get service information",
  "Understand your account",
  "Find nearby services",
];

export const AssistantInfoPanel: React.FC<AssistantInfoPanelProps> = ({
  isOpen,
  onClose,
}) => {
  const [showDemoCards, setShowDemoCards] = useState(false);

  if (!isOpen) return null;

  return (
    <aside className="rr-info-panel" aria-label="About Road Rescue Assistant">
      <div className="rr-info-header">
        <div className="rr-info-title-group">
          <span className="rr-info-badge-icon" aria-hidden="true">
            i
          </span>
          <h3>About Road Rescue Assistant</h3>
        </div>
        <button
          type="button"
          className="rr-btn-ghost"
          onClick={onClose}
          aria-label="Collapse assistant info panel"
        >
          ×
        </button>
      </div>

      <p className="rr-info-lead">
        Your smart assistant for roadside assistance, booking support and more.
      </p>

      <div className="rr-info-section">
        <h4>I can help you with:</h4>
        <ul className="rr-check-list">
          {HELP_ITEMS.map((item) => (
            <li key={item}>
              <span className="rr-check-circle" aria-hidden="true">
                ✓
              </span>
              <span>{item}</span>
            </li>
          ))}
        </ul>
      </div>

      <div className="rr-info-map-wrap">
        <MapPinCarIllustration />
      </div>

      <div className="rr-trusted-card">
        <span className="rr-shield-icon" aria-hidden="true">
          ✓
        </span>
        <div>
          <strong>Secure &amp; Trusted</strong>
          <span>Your data is safe with us</span>
        </div>
      </div>

      <div className="rr-info-preview-wrap">
        <button
          type="button"
          className="rr-btn-outline rr-full-width"
          onClick={() => setShowDemoCards((prev) => !prev)}
        >
          {showDemoCards ? "Hide Rich Card Preview" : "Preview Rich Response Cards"}
        </button>
        {showDemoCards && (
          <div className="rr-demo-preview-stack">
            <BookingStatusCard
              bookingCode="RR-DEMO-402"
              serviceType="Flatbed Tow"
              etaText="~18 mins (Demo)"
              location="I-95 Milepost 42 (Demo)"
            />
            <ProgressTracker
              title="Dispatch Tracker"
              steps={[
                { label: "Request Received", state: "done" },
                { label: "Driver Assigned", state: "done" },
                { label: "On the Way", state: "active" },
                { label: "Arriving Soon", state: "pending" },
              ]}
            />
          </div>
        )}
      </div>
    </aside>
  );
};

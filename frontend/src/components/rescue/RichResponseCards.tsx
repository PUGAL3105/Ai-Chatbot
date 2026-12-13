import React from "react";

export type BookingLifecycleStatus =
  | "pending"
  | "in_progress"
  | "completed"
  | "cancelled"
  | "failed";

export interface ProgressStep {
  label: string;
  state: "done" | "active" | "pending" | "cancelled" | "failed";
}

const STATUS_META: Record<
  BookingLifecycleStatus,
  { label: string; pillClass: string; icon: string }
> = {
  pending: { label: "Pending", pillClass: "status-pending", icon: "⏳" },
  in_progress: { label: "In Progress", pillClass: "status-in-progress", icon: "✓" },
  completed: { label: "Completed", pillClass: "status-completed", icon: "✓" },
  cancelled: { label: "Cancelled", pillClass: "status-cancelled", icon: "✕" },
  failed: { label: "Failed", pillClass: "status-failed", icon: "!" },
};

export function buildLifecycleSteps(
  status: BookingLifecycleStatus
): ProgressStep[] {
  if (status === "pending") {
    return [
      { label: "Request Received", state: "active" },
      { label: "Driver Assigned", state: "pending" },
      { label: "On the Way", state: "pending" },
      { label: "Arriving Soon", state: "pending" },
    ];
  }
  if (status === "completed") {
    return [
      { label: "Request Received", state: "done" },
      { label: "Driver Assigned", state: "done" },
      { label: "On the Way", state: "done" },
      { label: "Completed", state: "done" },
    ];
  }
  if (status === "cancelled") {
    return [
      { label: "Request Received", state: "done" },
      { label: "Cancelled", state: "cancelled" },
    ];
  }
  if (status === "failed") {
    return [
      { label: "Request Received", state: "done" },
      { label: "Dispatch Failed", state: "failed" },
    ];
  }
  return [
    { label: "Request Received", state: "done" },
    { label: "Driver Assigned", state: "done" },
    { label: "On the Way", state: "active" },
    { label: "Arriving Soon", state: "pending" },
  ];
}

export const ProgressTracker: React.FC<{
  title?: string;
  steps: ProgressStep[];
}> = ({ title, steps }) => (
  <div className="rr-tracker-wrap" aria-label={title || "Progress tracker"}>
    {title && <div className="rr-tracker-title">{title}</div>}
    <ol
      className="rr-h-progress"
      style={{ gridTemplateColumns: `repeat(${Math.max(1, steps.length)}, minmax(0, 1fr))` }}
    >
      {steps.map((step) => (
        <li key={step.label} className={`rr-h-step state-${step.state}`}>
          <span className="rr-h-node" aria-hidden="true">
            {step.state === "done"
              ? "✓"
              : step.state === "active"
                ? "🚗"
                : step.state === "cancelled"
                  ? "✕"
                  : step.state === "failed"
                    ? "!"
                    : "+"}
          </span>
          <span className="rr-h-label">{step.label}</span>
        </li>
      ))}
    </ol>
  </div>
);

export const BookingStatusCard: React.FC<{
  bookingCode?: string | null;
  status?: BookingLifecycleStatus;
  statusLabel?: string;
  serviceType?: string | null;
  etaText?: string | null;
  location?: string | null;
  isDemo?: boolean;
  steps?: ProgressStep[];
  timestamp?: string;
  onActionClick?: (prompt: string) => void;
}> = ({
  bookingCode,
  status = "in_progress",
  statusLabel,
  serviceType,
  etaText,
  location,
  isDemo = true,
  steps,
  timestamp,
  onActionClick,
}) => {
  if (!bookingCode?.trim() || !serviceType?.trim() || !location?.trim()) {
    return (
      <div className="rr-booking-card rr-booking-empty" role="status">
        <strong>Booking details unavailable</strong>
        <p>
          No active booking information was found in this response. Ask about a
          specific booking ID or request roadside assistance to begin.
        </p>
      </div>
    );
  }

  const meta = STATUS_META[status] ?? STATUS_META.in_progress;
  const resolvedSteps = steps ?? buildLifecycleSteps(status);

  return (
    <div className="rr-booking-card">
      <div className="rr-booking-top">
        <div className="rr-booking-title-row">
          <span className={`rr-booking-check ${meta.pillClass}`} aria-hidden="true">
            {meta.icon}
          </span>
          <strong className="rr-booking-code">Booking #{bookingCode}</strong>
        </div>
        <div className="rr-booking-badges">
          <span className={`rr-inprogress-pill ${meta.pillClass}`}>
            {statusLabel || meta.label}
          </span>
          {isDemo && <span className="rr-demo-badge">Demo Preview</span>}
        </div>
      </div>

      <div className="rr-booking-meta">
        <div>
          <span aria-hidden="true">🚗</span> <strong>Service:</strong> {serviceType}
        </div>
        <div>
          <span aria-hidden="true">📍</span> <strong>Location:</strong> {location}
        </div>
        {etaText && (
          <div>
            <span aria-hidden="true">🕒</span> <strong>ETA:</strong> {etaText}
          </div>
        )}
      </div>

      <ProgressTracker steps={resolvedSteps} />

      {onActionClick && (
        <div className="rr-booking-actions">
          <span className="rr-would-like">Would you like to:</span>
          <div className="rr-booking-btn-row">
            <button
              type="button"
              className="rr-booking-action-btn"
              onClick={() =>
                onActionClick("How can I track my roadside assistance driver on the map?")
              }
            >
              📍 Track on Map
            </button>
            <button
              type="button"
              className="rr-booking-action-btn"
              onClick={() =>
                onActionClick("Show me what booking details are included in a roadside request.")
              }
            >
              📄 View Details
            </button>
            <button
              type="button"
              className="rr-booking-action-btn"
              onClick={() =>
                onActionClick("How do I contact my assigned roadside assistance driver?")
              }
            >
              📞 Contact Driver
            </button>
          </div>
        </div>
      )}

      {timestamp && <div className="rr-booking-time">{timestamp}</div>}
    </div>
  );
};

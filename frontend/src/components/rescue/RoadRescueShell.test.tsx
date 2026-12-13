import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppSidebar } from "./AppSidebar";
import { AssistantInfoPanel } from "./AssistantInfoPanel";
import { ChatHistoryPanel } from "./ChatHistoryPanel";
import { BookingStatusCard, buildLifecycleSteps } from "./RichResponseCards";
import { AboutPanel, SettingsPanel } from "./SettingsAboutPanels";

describe("Road Rescue UI Shell Components", () => {
  it("renders AppSidebar with branding, tagline, navigation, and support button", () => {
    const onSelectView = vi.fn();
    const onContactSupport = vi.fn();

    render(
      <AppSidebar
        activeView="chat_home"
        onSelectView={onSelectView}
        onContactSupport={onContactSupport}
        isCollapsed={false}
        onToggleCollapse={vi.fn()}
        isMobileOpen={false}
        onCloseMobile={vi.fn()}
      />
    );

    expect(screen.getByText("Road Rescue")).toBeInTheDocument();
    expect(screen.getByText("Get Help. Stay Moving.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Chat History/i }));
    expect(onSelectView).toHaveBeenCalledWith("chat_history");

    fireEvent.click(screen.getByRole("button", { name: /Contact Support/i }));
    expect(onContactSupport).toHaveBeenCalled();
  });

  it("supports searching, renaming, and deleting with confirmation in ChatHistoryPanel", async () => {
    const onRename = vi.fn().mockResolvedValue(undefined);
    const onDelete = vi.fn().mockResolvedValue(undefined);

    render(
      <ChatHistoryPanel
        conversations={[
          {
            id: "c-1",
            title: "Towing Policy",
            created_at: "2026-12-12T10:00:00Z",
            updated_at: "2026-12-12T10:05:00Z",
            message_count: 2,
            last_message_preview: "Flatbed towing within 50 miles.",
            last_message_at: "2026-12-12T10:05:00Z",
          },
          {
            id: "c-2",
            title: "Battery Jump",
            created_at: "2026-12-12T09:00:00Z",
            updated_at: "2026-12-12T09:05:00Z",
            message_count: 2,
            last_message_preview: "Jump-start dispatch ETA.",
            last_message_at: "2026-12-12T09:05:00Z",
          },
        ]}
        activeConversationId={null}
        isAuthenticated={true}
        onSelectConversation={vi.fn()}
        onNewChat={vi.fn()}
        onRenameConversation={onRename}
        onDeleteConversation={onDelete}
        onRequireLogin={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText("Search conversations"), {
      target: { value: "Battery" },
    });
    expect(screen.queryByText("Towing Policy")).not.toBeInTheDocument();
    expect(screen.getByText("Battery Jump")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search conversations"), {
      target: { value: "" },
    });

    fireEvent.click(screen.getAllByRole("button", { name: "Rename" })[0]);
    fireEvent.change(screen.getByLabelText("Conversation title"), {
      target: { value: "Updated Towing Policy" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(onRename).toHaveBeenCalledWith("c-1", "Updated Towing Policy");
    });

    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Confirm Delete" }));
    await waitFor(() => {
      expect(onDelete).toHaveBeenCalledWith("c-1");
    });
  });

  it("renders AssistantInfoPanel with demo preview cards clearly labeled", () => {
    render(<AssistantInfoPanel isOpen={true} onClose={vi.fn()} />);

    expect(screen.getByText("About Road Rescue Assistant")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Preview Rich Response Cards" })
    );
    expect(screen.getByText("Booking #RR-DEMO-402")).toBeInTheDocument();
    expect(
      screen.getAllByText("Demo Preview").length
    ).toBeGreaterThanOrEqual(1);
  });

  it("renders SettingsPanel without exposing secrets and AboutPanel", () => {
    render(
      <>
        <SettingsPanel
          token={null}
          user={null}
          statusInfo={{
            status: "online",
            provider_configured: true,
            rag_enabled: true,
            allowed_routes: [],
          }}
          preferences={{
            theme: "light",
            enterToSend: true,
            showTimestamps: true,
          }}
          onUpdatePreferences={vi.fn()}
          onRequireLogin={vi.fn()}
        />
        <AboutPanel />
      </>
    );

    expect(screen.getByText("General & Theme Preference")).toBeInTheDocument();
    expect(screen.getByText("Yes (Backend)")).toBeInTheDocument();
    const aboutRegion = screen.getByRole("region", {
      name: "About Road Rescue AI Assistant",
    });
    expect(aboutRegion).toBeInTheDocument();
    expect(within(aboutRegion).getByText("What We Do")).toBeInTheDocument();
    expect(within(aboutRegion).getByText("How We Help")).toBeInTheDocument();
    expect(within(aboutRegion).getByText("Reliable Information")).toBeInTheDocument();
    expect(within(aboutRegion).getByText("User First")).toBeInTheDocument();
    expect(within(aboutRegion).getByText("Our Purpose")).toBeInTheDocument();
    expect(within(aboutRegion).queryByText(/Technology Stack/i)).not.toBeInTheDocument();
    expect(
      within(aboutRegion).queryByText(/FastAPI|pgvector|LiteLLM|Docker|Redis|JWT/i)
    ).not.toBeInTheDocument();
  });

  it("renders BookingStatusCard lifecycle states, long text, and empty fallback", () => {
    const { rerender } = render(
      <BookingStatusCard
        bookingCode="RR-2025-VERYLONG-BOOKING-ID-1234567890"
        status="pending"
        serviceType="Breakdown Assistance"
        location="123 Very Long Avenue Name, Coimbatore Industrial Corridor"
        etaText="25 min"
      />
    );
    expect(screen.getByText("Pending")).toBeInTheDocument();
    expect(buildLifecycleSteps("pending")[0].state).toBe("active");

    rerender(
      <BookingStatusCard
        bookingCode="RR-100"
        status="completed"
        serviceType="Flatbed Tow"
        location="42 Highway St"
      />
    );
    expect(screen.getByText("Completed", { selector: ".rr-inprogress-pill" })).toBeInTheDocument();
    expect(buildLifecycleSteps("completed").every((s) => s.state === "done")).toBe(true);

    rerender(
      <BookingStatusCard
        bookingCode="RR-101"
        status="cancelled"
        serviceType="Jump Start"
        location="10 Oak Rd"
      />
    );
    expect(screen.getByText("Cancelled", { selector: ".rr-inprogress-pill" })).toBeInTheDocument();
    expect(buildLifecycleSteps("cancelled")[1].state).toBe("cancelled");

    rerender(
      <BookingStatusCard
        bookingCode="RR-102"
        status="failed"
        serviceType="Lockout"
        location="99 Pine Rd"
      />
    );
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(buildLifecycleSteps("failed")[1].state).toBe("failed");

    rerender(<BookingStatusCard bookingCode="" serviceType="" location="" />);
    expect(screen.getByText("Booking details unavailable")).toBeInTheDocument();
  });
});

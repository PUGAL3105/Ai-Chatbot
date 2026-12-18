import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ChatPanel } from "./ChatPanel";
import { chatApi } from "../../services/chatApi";

vi.mock("../../services/chatApi", async () => {
  const actual = await vi.importActual<typeof import("../../services/chatApi")>(
    "../../services/chatApi"
  );
  return {
    ...actual,
    chatApi: {
      getStatus: vi.fn(),
      listConversations: vi.fn(),
      getConversation: vi.fn(),
      renameConversation: vi.fn(),
      deleteConversation: vi.fn(),
      sendMessage: vi.fn(),
      sendMessageStream: vi.fn(),
      submitFeedback: vi.fn(),
      confirmAction: vi.fn(),
      login: vi.fn(),
      getMe: vi.fn(),
      listDocuments: vi.fn(),
      ingestDocument: vi.fn(),
    },
  };
});

describe("ChatPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(chatApi.getStatus).mockResolvedValue({
      status: "online",
      provider_configured: true,
      rag_enabled: true,
      allowed_routes: [
        { route_key: "reports", label: "Open Reports" },
        { route_key: "dashboard", label: "Open Dashboard" },
      ],
    });
    vi.mocked(chatApi.listConversations).mockResolvedValue([]);
  });

  it("renders welcome screen and suggested prompts, streams message, and displays citations + navigation", async () => {
    const onNavigate = vi.fn();
    vi.mocked(chatApi.sendMessageStream).mockImplementation(
      async (_token, _message, _convoId, callbacks) => {
        callbacks.onMeta?.({
          conversation_id: "convo-1",
          sources: [
            {
              document_id: "doc-1",
              document_title: "User Guide",
              page: 4,
              section: "Reports",
              chunk_id: "chunk-1",
              score: 0.91,
            },
          ],
        });
        callbacks.onDelta?.("Open the Reports page ");
        callbacks.onDelta?.("and select Download.");
        callbacks.onDone?.({
          message_id: "msg-1",
          suggested_navigation: { route_key: "reports", label: "Open Reports" },
          pending_action: null,
        });
      }
    );

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={onNavigate}
        onRequireLogin={vi.fn()}
      />
    );

    expect(
      screen.getByText("I'm your Road Rescue AI Assistant.")
    ).toBeInTheDocument();
    expect(screen.getByText("Check Booking Status")).toBeInTheDocument();

    const input = screen.getByLabelText("Message input");
    fireEvent.change(input, { target: { value: "Where can I find my report?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));

    await waitFor(() => {
      expect(
        screen.getByText("Open the Reports page and select Download.")
      ).toBeInTheDocument();
    });

    expect(screen.getByText(/User Guide > Reports \(p\. 4\)/)).toBeInTheDocument();
    const navBtn = screen.getByRole("button", { name: "Open Reports" });
    fireEvent.click(navBtn);
    expect(onNavigate).toHaveBeenCalledWith("reports");
  });

  it("renders action preview card and requires explicit confirmation", async () => {
    vi.mocked(chatApi.sendMessageStream).mockImplementation(
      async (_token, _message, _convoId, callbacks) => {
        callbacks.onMeta?.({ conversation_id: "convo-2", sources: [] });
        callbacks.onDelta?.("I prepared a support ticket draft. Please confirm below.");
        callbacks.onDone?.({
          message_id: "msg-2",
          suggested_navigation: null,
          pending_action: {
            action_id: "act-1",
            action_type: "create_support_ticket",
            title: "Create support ticket",
            summary: "Unable to download my report",
            payload: { summary: "Unable to download my report", category: "reports" },
            status: "pending",
          },
        });
      }
    );
    vi.mocked(chatApi.confirmAction).mockResolvedValue({
      success: true,
      action_id: "act-1",
      status: "executed",
      message: "Support ticket SUP-ACT1 created successfully.",
      result: { ticket_id: "SUP-ACT1" },
    });

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText("Help with My Account"));

    await waitFor(() => {
      expect(screen.getByText("Confirm this action")).toBeInTheDocument();
    });

    expect(screen.getByText("Create support ticket")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => {
      expect(
        screen.getByText("Support ticket SUP-ACT1 created successfully.")
      ).toBeInTheDocument();
    });
    expect(chatApi.confirmAction).toHaveBeenCalledWith("jwt-token", "act-1", true);
  });

  it("shows error banner with retry when backend fails", async () => {
    vi.mocked(chatApi.sendMessageStream).mockRejectedValueOnce(
      new Error("Network error")
    );

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    const input = screen.getByLabelText("Message input");
    fireEvent.change(input, { target: { value: "Help" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("sanitizes raw HTML/script payloads as inert text", async () => {
    vi.mocked(chatApi.sendMessageStream).mockImplementation(
      async (_token, _message, _convoId, callbacks) => {
        callbacks.onMeta?.({ conversation_id: "convo-3", sources: [] });
        callbacks.onDelta?.('Safe text <script>alert("xss")</script>');
        callbacks.onDone?.({
          message_id: "msg-3",
          suggested_navigation: null,
          pending_action: null,
        });
      }
    );

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    const input = screen.getByLabelText("Message input");
    fireEvent.change(input, { target: { value: "Test" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));

    await waitFor(() => {
      expect(screen.getByText(/<script>alert\("xss"\)<\/script>/)).toBeInTheDocument();
    });
    expect(document.querySelector("script")).toBeNull();
  });

  it("triggers quick question prompt on click", async () => {
    vi.mocked(chatApi.sendMessageStream).mockImplementation(
      async (_token, _message, _convoId, callbacks) => {
        callbacks.onMeta?.({ conversation_id: "convo-quick", sources: [] });
        callbacks.onDelta?.("Road Rescue covers metro and highway corridors 24/7.");
        callbacks.onDone?.({
          message_id: "msg-quick",
          suggested_navigation: null,
          pending_action: null,
        });
      }
    );

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText("View Service Areas"));

    await waitFor(() => {
      expect(
        screen.getByText("Road Rescue covers metro and highway corridors 24/7.")
      ).toBeInTheDocument();
    });
  });

  it("renders live SSE agent progress steps and real BookingStatusCard from done.booking_data", async () => {
    vi.mocked(chatApi.sendMessageStream).mockImplementation(
      async (_token, _message, _convoId, callbacks) => {
        callbacks.onMeta?.({ conversation_id: "convo-agent", sources: [] });
        callbacks.onAgentEvent?.("tool.started", {
          event: "tool.started",
          detail: "Creating roadside assistance booking",
        });
        callbacks.onAgentEvent?.("tool.completed", {
          event: "tool.completed",
          detail: "Completed: Creating roadside assistance booking",
        });
        callbacks.onDelta?.("Your battery assistance booking is confirmed.");
        callbacks.onDone?.({
          message_id: "msg-agent",
          suggested_navigation: null,
          pending_action: null,
          booking_data: {
            booking_code: "RR-LIVE-900",
            service_type: "Battery Assistance",
            location: "123 Main Street, Coimbatore",
            status: "in_progress",
            eta_text: "15 min",
          },
        });
      }
    );

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText("Message input"), {
      target: { value: "Arrange battery assistance" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));

    await waitFor(() => {
      expect(screen.getByText("Booking #RR-LIVE-900")).toBeInTheDocument();
    });
    expect(
      screen.getByText("Completed: Creating roadside assistance booking")
    ).toBeInTheDocument();
    expect(screen.queryByText("Demo Preview")).not.toBeInTheDocument();
  });

  it("enforces admin permission on PDF/DOCX attachments and allows admin upload", async () => {
    vi.mocked(chatApi.ingestDocument).mockResolvedValue({
      success: true,
      chunks_created: 3,
      document: {
        id: "doc-99",
        title: "handbook",
        filename: "handbook.pdf",
        content_type: "application/pdf",
        version: 1,
        access_scope: ["user", "admin"],
        status: "active",
        checksum: "abc",
        chunk_count: 3,
        created_at: "2026-12-09T10:00:00Z",
        updated_at: "2026-12-09T10:00:00Z",
      },
    });

    const regularUser = {
      id: "u1",
      email: "user@example.com",
      full_name: "Demo User",
      status: "active",
      roles: ["user"],
      permissions: ["chat:use"],
      created_at: "2026-12-09T10:00:00Z",
    };

    const { rerender } = render(
      <ChatPanel
        token="jwt-token"
        user={regularUser}
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    const fileInput = screen.getByLabelText("Attach PDF or DOCX document");
    const pdfFile = new File(["%PDF-1.4 test"], "handbook.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Only administrators/i);
    });
    expect(chatApi.ingestDocument).not.toHaveBeenCalled();

    const adminUser = {
      ...regularUser,
      roles: ["admin"],
      permissions: ["chat:use", "documents:manage"],
    };
    rerender(
      <ChatPanel
        token="jwt-token"
        user={adminUser}
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/Indexed "handbook"/);
    });
  });

  it("stops streaming on Stop click and preserves partial assistant text", async () => {
    vi.mocked(chatApi.sendMessageStream).mockImplementation(
      async (_token, _message, _convoId, callbacks, signal) => {
        callbacks.onMeta?.({ conversation_id: "convo-stop", sources: [] });
        callbacks.onDelta?.("Partial streamed answer");
        await new Promise<void>((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"));
          });
        });
      }
    );

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onClose={vi.fn()}
        onNavigate={vi.fn()}
        onRequireLogin={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText("Message input"), {
      target: { value: "Long question" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));

    await waitFor(() => {
      expect(screen.getByText("Partial streamed answer")).toBeInTheDocument();
    });

    fireEvent.click(
      screen.getAllByRole("button", { name: "Stop generating" })[0]
    );

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Generation stopped.");
    });
    expect(screen.getByText("Partial streamed answer")).toBeInTheDocument();
  });

  it("dispatches frontend_action from SSE done event", async () => {
    const onFrontendAction = vi.fn();
    vi.spyOn(chatApi, "sendMessageStream").mockImplementationOnce(
      async (_token, _msg, _cid, callbacks) => {
        callbacks.onMeta?.({ conversation_id: "c-fe-1", sources: [] });
        callbacks.onDelta?.("Opening your chat history now.");
        callbacks.onDone?.({
          message_id: "m-fe-1",
          suggested_navigation: null,
          pending_action: null,
          frontend_action: { action: "OPEN_CHAT_HISTORY", reason: "User asked" },
        });
      }
    );

    render(
      <ChatPanel
        token="jwt-token"
        isOpen={true}
        onNavigate={vi.fn()}
        onFrontendAction={onFrontendAction}
        onRequireLogin={vi.fn()}
      />
    );

    const input = screen.getByLabelText("Message input");
    fireEvent.change(input, { target: { value: "Open chat history" } });
    fireEvent.click(screen.getByLabelText("Send message"));

    await waitFor(() => {
      expect(onFrontendAction).toHaveBeenCalledWith({
        action: "OPEN_CHAT_HISTORY",
        reason: "User asked",
      });
    });
  });
});

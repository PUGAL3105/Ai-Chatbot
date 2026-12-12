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

    expect(screen.getByText("Welcome to AI Assistant")).toBeInTheDocument();
    expect(screen.getByText("Find a feature")).toBeInTheDocument();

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

    fireEvent.click(screen.getByText("Contact support"));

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

  it("supports searching and renaming conversations in the sidebar", async () => {
    vi.mocked(chatApi.listConversations).mockResolvedValue([
      {
        id: "c-1",
        title: "Reports Help",
        created_at: "2026-12-09T10:00:00Z",
        updated_at: "2026-12-09T10:05:00Z",
        message_count: 2,
        last_message_preview: "Open Reports and click Download.",
        last_message_at: "2026-12-09T10:05:00Z",
      },
      {
        id: "c-2",
        title: "Billing Question",
        created_at: "2026-12-09T09:00:00Z",
        updated_at: "2026-12-09T09:05:00Z",
        message_count: 2,
        last_message_preview: "Monthly invoices are under Settings.",
        last_message_at: "2026-12-09T09:05:00Z",
      },
    ]);
    vi.mocked(chatApi.renameConversation).mockResolvedValue({
      id: "c-1",
      title: "Q4 Reports Guide",
      created_at: "2026-12-09T10:00:00Z",
      updated_at: "2026-12-09T10:10:00Z",
      message_count: 2,
      last_message_preview: "Open Reports and click Download.",
      last_message_at: "2026-12-09T10:05:00Z",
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

    await waitFor(() => {
      expect(screen.getByText("Reports Help")).toBeInTheDocument();
    });

    const searchInput = screen.getByLabelText("Search conversations");
    fireEvent.change(searchInput, { target: { value: "Billing" } });
    expect(screen.queryByText("Reports Help")).not.toBeInTheDocument();
    expect(screen.getByText("Billing Question")).toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: "" } });
    fireEvent.click(screen.getByLabelText("Rename conversation Reports Help"));

    const renameInput = screen.getByLabelText("Rename conversation title");
    fireEvent.change(renameInput, { target: { value: "Q4 Reports Guide" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.getByText("Q4 Reports Guide")).toBeInTheDocument();
    });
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

    fireEvent.click(screen.getByRole("button", { name: "Stop generation" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Generation stopped.");
    });
    expect(screen.getByText("Partial streamed answer")).toBeInTheDocument();
  });
});

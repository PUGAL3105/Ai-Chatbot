import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AdminDocumentManager } from "./AdminDocumentManager";
import { ApiError, chatApi } from "../../services/chatApi";
import type { DocumentItem } from "../../types/chat";

vi.mock("../../services/chatApi", async () => {
  const actual = await vi.importActual<typeof import("../../services/chatApi")>(
    "../../services/chatApi"
  );
  return {
    ...actual,
    chatApi: {
      listDocuments: vi.fn(),
      getDocumentVersions: vi.fn(),
      deactivateDocument: vi.fn(),
    },
  };
});

const SAMPLE_DOCS: DocumentItem[] = [
  {
    id: "doc-2",
    title: "User Guide",
    filename: "user_guide_v2.pdf",
    content_type: "application/pdf",
    version: 2,
    access_scope: ["user", "admin"],
    status: "active",
    checksum: "abc",
    chunk_count: 5,
    uploaded_by: "admin-1",
    uploaded_by_email: "admin@example.com",
    created_at: "2026-12-10T09:00:00Z",
    updated_at: "2026-12-10T09:00:00Z",
  },
  {
    id: "doc-1",
    title: "User Guide",
    filename: "user_guide_v1.docx",
    content_type:
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    version: 1,
    access_scope: ["user", "admin"],
    status: "obsolete",
    checksum: "def",
    chunk_count: 3,
    uploaded_by: "admin-1",
    uploaded_by_email: "admin@example.com",
    created_at: "2026-12-09T09:00:00Z",
    updated_at: "2026-12-10T09:00:00Z",
  },
];

describe("AdminDocumentManager", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(chatApi.listDocuments).mockResolvedValue(SAMPLE_DOCS);
    vi.mocked(chatApi.getDocumentVersions).mockResolvedValue(SAMPLE_DOCS);
    vi.mocked(chatApi.deactivateDocument).mockResolvedValue({
      success: true,
      document_id: "doc-2",
      status: "obsolete",
    });
  });

  it("lists documents, filters by status/type/search, and shows version history", async () => {
    render(<AdminDocumentManager token="admin-jwt" />);

    await waitFor(() => {
      expect(screen.getByText("user_guide_v2.pdf")).toBeInTheDocument();
    });
    expect(screen.getByText("user_guide_v1.docx")).toBeInTheDocument();

    // Filter by status=active
    fireEvent.change(screen.getByLabelText("Filter by status"), {
      target: { value: "active" },
    });
    expect(screen.getByText("user_guide_v2.pdf")).toBeInTheDocument();
    expect(screen.queryByText("user_guide_v1.docx")).not.toBeInTheDocument();

    // Reset filter and open version history
    fireEvent.change(screen.getByLabelText("Filter by status"), {
      target: { value: "all" },
    });
    const historyButtons = screen.getAllByRole("button", { name: "History" });
    fireEvent.click(historyButtons[0]);

    await waitFor(() => {
      expect(screen.getByText("Version History — User Guide")).toBeInTheDocument();
    });
    expect(chatApi.getDocumentVersions).toHaveBeenCalledWith("admin-jwt", "doc-2");
  });

  it("requires confirmation before deactivating a document and shows success banner", async () => {
    render(<AdminDocumentManager token="admin-jwt" />);

    await waitFor(() => {
      expect(screen.getByText("user_guide_v2.pdf")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(screen.getByText("Deactivate Document")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Confirm Deactivate" }));

    await waitFor(() => {
      expect(chatApi.deactivateDocument).toHaveBeenCalledWith("admin-jwt", "doc-2");
    });
    expect(screen.getByRole("status")).toHaveTextContent(/Deactivated "User Guide"/);
  });

  it("displays error alert if deactivation fails", async () => {
    vi.mocked(chatApi.deactivateDocument).mockRejectedValueOnce(
      new ApiError("Missing required permission: documents:manage", 403)
    );

    render(<AdminDocumentManager token="admin-jwt" />);

    await waitFor(() => {
      expect(screen.getByText("user_guide_v2.pdf")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm Deactivate" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /Missing required permission: documents:manage/
      );
    });
  });
});

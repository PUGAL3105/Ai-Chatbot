import React, { useCallback, useEffect, useState } from "react";
import { ApiError, chatApi } from "../../services/chatApi";
import type { DocumentItem } from "../../types/chat";

interface AdminDocumentManagerProps {
  token: string;
  refreshTrigger?: number;
}

function getFileTypeLabel(doc: DocumentItem): "PDF" | "DOCX" | "OTHER" {
  const lower = doc.filename.toLowerCase();
  if (lower.endsWith(".pdf") || doc.content_type.includes("pdf")) {
    return "PDF";
  }
  if (
    lower.endsWith(".docx") ||
    doc.content_type.includes("wordprocessingml")
  ) {
    return "DOCX";
  }
  return "OTHER";
}

function formatDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString([], {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const AdminDocumentManager: React.FC<AdminDocumentManagerProps> = ({
  token,
  refreshTrigger = 0,
}) => {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [typeFilter, setTypeFilter] = useState<string>("all");

  const [notice, setNotice] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  const [confirmDoc, setConfirmDoc] = useState<DocumentItem | null>(null);
  const [isDeactivating, setIsDeactivating] = useState(false);

  const [historyDoc, setHistoryDoc] = useState<DocumentItem | null>(null);
  const [versions, setVersions] = useState<DocumentItem[]>([]);
  const [isLoadingVersions, setIsLoadingVersions] = useState(false);

  const loadDocuments = useCallback(async () => {
    setIsLoading(true);
    try {
      const rows = await chatApi.listDocuments(token, true);
      setDocuments(rows);
    } catch (err) {
      setNotice({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Failed to load document lifecycle inventory.",
      });
    } finally {
      setIsLoading(false);
    }
  }, [token]);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments, refreshTrigger]);

  const handleOpenHistory = async (doc: DocumentItem) => {
    setHistoryDoc(doc);
    setVersions([]);
    setIsLoadingVersions(true);
    try {
      const list = await chatApi.getDocumentVersions(token, doc.id);
      setVersions(list);
    } catch (err) {
      setNotice({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Unable to load document version history.",
      });
      setHistoryDoc(null);
    } finally {
      setIsLoadingVersions(false);
    }
  };

  const handleConfirmDeactivate = async () => {
    if (!confirmDoc) return;
    setIsDeactivating(true);
    setNotice(null);
    try {
      await chatApi.deactivateDocument(token, confirmDoc.id);
      setNotice({
        kind: "success",
        text: `Deactivated "${confirmDoc.title}" (v${confirmDoc.version}). It is now excluded from RAG retrieval.`,
      });
      setConfirmDoc(null);
      await loadDocuments();
    } catch (err) {
      setNotice({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Failed to deactivate document.",
      });
    } finally {
      setIsDeactivating(false);
    }
  };

  const filteredDocs = documents.filter((doc) => {
    const q = searchQuery.trim().toLowerCase();
    if (q) {
      const matchesQuery =
        doc.title.toLowerCase().includes(q) ||
        doc.filename.toLowerCase().includes(q) ||
        (doc.uploaded_by_email ?? "").toLowerCase().includes(q);
      if (!matchesQuery) return false;
    }
    if (statusFilter !== "all" && doc.status.toLowerCase() !== statusFilter) {
      return false;
    }
    const typeLabel = getFileTypeLabel(doc).toLowerCase();
    if (typeFilter !== "all" && typeLabel !== typeFilter) {
      return false;
    }
    return true;
  });

  return (
    <div className="admin-doc-manager">
      <div className="admin-doc-header">
        <div>
          <h3>Document Lifecycle Management</h3>
          <p className="host-subtitle">
            Inspect active and obsolete document versions, owners, and deactivate
            outdated knowledge sources.
          </p>
        </div>
        <button
          type="button"
          className="host-secondary-btn"
          onClick={loadDocuments}
          disabled={isLoading}
        >
          {isLoading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {notice && (
        <div
          className={`admin-notice admin-notice-${notice.kind}`}
          role={notice.kind === "error" ? "alert" : "status"}
        >
          <span>{notice.text}</span>
          <button
            type="button"
            className="admin-notice-close"
            onClick={() => setNotice(null)}
            aria-label="Dismiss notification"
          >
            ×
          </button>
        </div>
      )}

      <div className="admin-doc-filters">
        <input
          type="search"
          className="admin-filter-input"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search by title, filename, or owner..."
          aria-label="Search documents"
        />
        <select
          className="admin-filter-select"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          aria-label="Filter by status"
        >
          <option value="all">All Statuses</option>
          <option value="active">Active</option>
          <option value="obsolete">Obsolete</option>
          <option value="processing">Processing</option>
          <option value="failed">Failed</option>
        </select>
        <select
          className="admin-filter-select"
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          aria-label="Filter by file type"
        >
          <option value="all">All File Types</option>
          <option value="pdf">PDF</option>
          <option value="docx">DOCX</option>
        </select>
      </div>

      {isLoading ? (
        <p className="admin-doc-state" role="status">
          Loading document inventory...
        </p>
      ) : filteredDocs.length === 0 ? (
        <p className="admin-doc-state">
          No documents match the current search or filter criteria.
        </p>
      ) : (
        <div className="admin-doc-table-wrap">
          <table className="host-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>Type</th>
                <th>Version</th>
                <th>Status</th>
                <th>Scope</th>
                <th>Owner</th>
                <th>Uploaded</th>
                <th>Chunks</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredDocs.map((doc) => {
                const fileType = getFileTypeLabel(doc);
                const statusLower = doc.status.toLowerCase();
                return (
                  <tr key={doc.id}>
                    <td>
                      <div className="admin-doc-title">{doc.title}</div>
                      <div className="admin-doc-filename">{doc.filename}</div>
                    </td>
                    <td>
                      <span className="admin-type-badge">{fileType}</span>
                    </td>
                    <td>v{doc.version}</td>
                    <td>
                      <span className={`admin-status-badge status-${statusLower}`}>
                        {doc.status.toUpperCase()}
                      </span>
                    </td>
                    <td>{doc.access_scope.join(", ")}</td>
                    <td>{doc.uploaded_by_email || "System"}</td>
                    <td>{formatDate(doc.created_at)}</td>
                    <td>{doc.chunk_count}</td>
                    <td>
                      <div className="admin-row-actions">
                        <button
                          type="button"
                          className="host-secondary-btn"
                          onClick={() => handleOpenHistory(doc)}
                        >
                          History
                        </button>
                        {statusLower === "active" && (
                          <button
                            type="button"
                            className="admin-danger-btn"
                            onClick={() => setConfirmDoc(doc)}
                          >
                            Deactivate
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {confirmDoc && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Confirm document deactivation"
        >
          <div className="modal-card">
            <div className="modal-header">
              <h2>Deactivate Document</h2>
              <button
                type="button"
                className="modal-close"
                onClick={() => setConfirmDoc(null)}
                aria-label="Close confirmation dialog"
              >
                ×
              </button>
            </div>
            <p className="admin-confirm-text">
              Are you sure you want to deactivate{" "}
              <strong>{confirmDoc.title}</strong> (v{confirmDoc.version})?
            </p>
            <p className="modal-hint">
              Deactivated documents are marked OBSOLETE and immediately excluded
              from RAG retrieval while preserving version and audit history.
            </p>
            <div className="admin-modal-actions">
              <button
                type="button"
                className="host-secondary-btn"
                disabled={isDeactivating}
                onClick={() => setConfirmDoc(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="admin-danger-btn"
                disabled={isDeactivating}
                onClick={handleConfirmDeactivate}
              >
                {isDeactivating ? "Deactivating..." : "Confirm Deactivate"}
              </button>
            </div>
          </div>
        </div>
      )}

      {historyDoc && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Document version history"
        >
          <div className="modal-card modal-card-wide">
            <div className="modal-header">
              <h2>Version History — {historyDoc.title}</h2>
              <button
                type="button"
                className="modal-close"
                onClick={() => setHistoryDoc(null)}
                aria-label="Close version history"
              >
                ×
              </button>
            </div>

            {isLoadingVersions ? (
              <p className="admin-doc-state">Loading version history...</p>
            ) : versions.length === 0 ? (
              <p className="admin-doc-state">No versions recorded.</p>
            ) : (
              <div className="admin-doc-table-wrap">
                <table className="host-table">
                  <thead>
                    <tr>
                      <th>Version</th>
                      <th>Status</th>
                      <th>Filename</th>
                      <th>Owner</th>
                      <th>Uploaded</th>
                      <th>Chunks</th>
                    </tr>
                  </thead>
                  <tbody>
                    {versions.map((ver) => (
                      <tr key={ver.id}>
                        <td>v{ver.version}</td>
                        <td>
                          <span
                            className={`admin-status-badge status-${ver.status.toLowerCase()}`}
                          >
                            {ver.status.toUpperCase()}
                          </span>
                        </td>
                        <td>{ver.filename}</td>
                        <td>{ver.uploaded_by_email || "System"}</td>
                        <td>{formatDate(ver.created_at)}</td>
                        <td>{ver.chunk_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

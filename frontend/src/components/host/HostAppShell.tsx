import React, { useEffect, useState } from "react";
import { ApiError, chatApi } from "../../services/chatApi";
import type { DocumentItem, RouteKey, UserProfile } from "../../types/chat";
import { AdminDocumentManager } from "./AdminDocumentManager";

interface HostAppShellProps {
  activeRoute: RouteKey;
  onSelectRoute: (route: RouteKey) => void;
  user: UserProfile | null;
  token: string | null;
  onOpenLogin: () => void;
  onLogout: () => void;
}

const NAV_ITEMS: { key: RouteKey; label: string }[] = [
  { key: "dashboard", label: "Dashboard" },
  { key: "my_requests", label: "My Requests" },
  { key: "reports", label: "Reports" },
  { key: "help_center", label: "Help Center" },
  { key: "settings", label: "Settings" },
];

export const HostAppShell: React.FC<HostAppShellProps> = ({
  activeRoute,
  onSelectRoute,
  user,
  token,
  onOpenLogin,
  onLogout,
}) => {
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadScope, setUploadScope] = useState("user,admin");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [docRefreshKey, setDocRefreshKey] = useState(0);

  const isAdmin = user?.roles.includes("admin") ?? false;

  useEffect(() => {
    if (!token || (activeRoute !== "help_center" && activeRoute !== "settings")) {
      return;
    }
    chatApi
      .listDocuments(token)
      .then(setDocs)
      .catch(() => setDocs([]));
  }, [token, activeRoute]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !uploadFile || !uploadTitle.trim()) return;
    setUploadStatus("Ingesting document...");
    try {
      const res = await chatApi.ingestDocument(
        token,
        uploadFile,
        uploadTitle.trim(),
        uploadScope
      );
      setUploadStatus(
        `Ingested "${res.document.title}" v${res.document.version} (${res.chunks_created} chunks).`
      );
      setUploadTitle("");
      setUploadFile(null);
      setDocRefreshKey((prev) => prev + 1);
      const refreshed = await chatApi.listDocuments(token);
      setDocs(refreshed);
    } catch (err) {
      setUploadStatus(
        err instanceof ApiError ? err.message : "Document ingestion failed."
      );
    }
  };

  return (
    <div className="host-shell">
      <aside className="host-sidebar" aria-label="Application menu">
        <div className="host-brand">
          <div className="host-dots" aria-hidden="true">
            <span className="dot-red" />
            <span className="dot-amber" />
            <span className="dot-green" />
          </div>
          <span className="host-app-name">Existing Application</span>
        </div>

        <div className="host-menu-heading">APP MENU</div>
        <nav className="host-nav">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`host-nav-item ${activeRoute === item.key ? "active" : ""}`}
              onClick={() => onSelectRoute(item.key)}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="host-user-footer">
          {user ? (
            <>
              <div className="host-user-name">{user.full_name}</div>
              <div className="host-user-role">
                Role: {user.roles.join(", ")}
              </div>
              <button
                type="button"
                className="host-auth-btn"
                onClick={onLogout}
              >
                Sign out
              </button>
            </>
          ) : (
            <button
              type="button"
              className="host-auth-btn primary"
              onClick={onOpenLogin}
            >
              Sign in
            </button>
          )}
        </div>
      </aside>

      <main className="host-main">
        {activeRoute === "dashboard" && (
          <div className="host-page">
            <h1>Dashboard</h1>
            <p className="host-subtitle">
              Welcome back. Here is your application overview.
            </p>
            <div className="host-card-grid">
              <div className="host-card">
                <h3>Overview</h3>
                <p>Summary information across active workflows.</p>
              </div>
              <div className="host-card">
                <h3>Recent activity</h3>
                <p>Latest updates and status changes.</p>
              </div>
              <div className="host-card">
                <h3>Quick actions</h3>
                <p>Common tasks and guided navigation.</p>
              </div>
            </div>
            <div className="host-table-card">
              <h3>Main page content / data table area</h3>
              <p>
                Use the floating <strong>Ask AI</strong> launcher in the bottom-right corner
                to ask questions grounded in approved help documents while keeping this page usable.
              </p>
            </div>
          </div>
        )}

        {activeRoute === "my_requests" && (
          <div className="host-page">
            <h1>My Requests</h1>
            <p className="host-subtitle">
              Track submitted service requests and their current status.
            </p>
            <div className="host-table-card">
              <table className="host-table">
                <thead>
                  <tr>
                    <th>Request ID</th>
                    <th>Title</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>REQ-1042</td>
                    <td>Quarterly analytics export access</td>
                    <td>In Progress</td>
                  </tr>
                  <tr>
                    <td>REQ-1038</td>
                    <td>Team workspace onboarding</td>
                    <td>Approved</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeRoute === "reports" && (
          <div className="host-page">
            <h1>Reports</h1>
            <p className="host-subtitle">
              Choose a report below and select Download to export.
            </p>
            <div className="host-table-card">
              <table className="host-table">
                <thead>
                  <tr>
                    <th>Report</th>
                    <th>Period</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Monthly Usage Summary</td>
                    <td>November 2026</td>
                    <td>
                      <button type="button" className="host-secondary-btn">
                        Download
                      </button>
                    </td>
                  </tr>
                  <tr>
                    <td>Service SLA Audit</td>
                    <td>Q4 2026</td>
                    <td>
                      <button type="button" className="host-secondary-btn">
                        Download
                      </button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeRoute === "help_center" && (
          <div className="host-page">
            <h1>Help Center</h1>
            <p className="host-subtitle">
              Approved knowledge base documents accessible to your current role.
            </p>
            <div className="host-table-card">
              {!token ? (
                <p>Sign in to view documents approved for your role.</p>
              ) : docs.length === 0 ? (
                <p>No active documents found for your role.</p>
              ) : (
                <table className="host-table">
                  <thead>
                    <tr>
                      <th>Title</th>
                      <th>Version</th>
                      <th>Scope</th>
                      <th>Chunks</th>
                    </tr>
                  </thead>
                  <tbody>
                    {docs.map((doc) => (
                      <tr key={doc.id}>
                        <td>{doc.title}</td>
                        <td>v{doc.version}</td>
                        <td>{doc.access_scope.join(", ")}</td>
                        <td>{doc.chunk_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}

        {activeRoute === "settings" && (
          <div className="host-page">
            <h1>Settings</h1>
            <p className="host-subtitle">
              Account details and administrator document ingestion.
            </p>
            <div className="host-table-card">
              <h3>Document Ingestion (Admin Only)</h3>
              {!isAdmin ? (
                <p>
                  Sign in as an <strong>admin</strong> user to upload and version
                  approved PDF or DOCX documents for RAG retrieval.
                </p>
              ) : (
                <form className="host-upload-form" onSubmit={handleUpload}>
                  <label>
                    Document Title
                    <input
                      type="text"
                      value={uploadTitle}
                      onChange={(e) => setUploadTitle(e.target.value)}
                      placeholder="e.g. User Guide"
                      required
                    />
                  </label>
                  <label>
                    Allowed Roles (comma-separated)
                    <input
                      type="text"
                      value={uploadScope}
                      onChange={(e) => setUploadScope(e.target.value)}
                      placeholder="user,admin"
                      required
                    />
                  </label>
                  <label>
                    PDF or DOCX File
                    <input
                      type="file"
                      accept=".pdf,.docx"
                      onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
                      required
                    />
                  </label>
                  <button type="submit" className="host-primary-btn">
                    Upload &amp; Index Document
                  </button>
                  {uploadStatus && <p className="host-upload-status">{uploadStatus}</p>}
                </form>
              )}
            </div>

            {isAdmin && token && (
              <div className="host-table-card host-section-gap">
                <AdminDocumentManager
                  token={token}
                  refreshTrigger={docRefreshKey}
                />
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
};

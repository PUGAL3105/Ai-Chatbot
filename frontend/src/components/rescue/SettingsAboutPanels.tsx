import React, { useState } from "react";
import { ApiError, chatApi } from "../../services/chatApi";
import type { ChatStatusResponse, UserProfile } from "../../types/chat";
import { AdminDocumentManager } from "../host/AdminDocumentManager";

export interface ChatPreferences {
  theme: "light" | "soft-blue";
  enterToSend: boolean;
  showTimestamps: boolean;
}

interface SettingsPanelProps {
  token: string | null;
  user: UserProfile | null;
  statusInfo: ChatStatusResponse | null;
  preferences: ChatPreferences;
  onUpdatePreferences: (next: ChatPreferences) => void;
  onRequireLogin: () => void;
}

export const SettingsPanel: React.FC<SettingsPanelProps> = ({
  token,
  user,
  statusInfo,
  preferences,
  onUpdatePreferences,
  onRequireLogin,
}) => {
  const isAdmin = user?.roles.includes("admin") ?? false;
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadScope, setUploadScope] = useState("user,admin");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [docRefreshKey, setDocRefreshKey] = useState(0);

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
    } catch (err) {
      setUploadStatus(
        err instanceof ApiError ? err.message : "Document ingestion failed."
      );
    }
  };

  return (
    <section className="rr-page-panel" aria-label="Settings">
      <div className="rr-page-header">
        <div>
          <h2>Settings</h2>
          <p>
            Configure workspace preferences, review backend AI status, and
            manage approved knowledge base documents.
          </p>
        </div>
      </div>

      <div className="rr-settings-grid">
        <div className="rr-card">
          <h3>General &amp; Theme Preference</h3>
          <label className="rr-field">
            <span>Interface Theme</span>
            <select
              value={preferences.theme}
              onChange={(e) =>
                onUpdatePreferences({
                  ...preferences,
                  theme: e.target.value as ChatPreferences["theme"],
                })
              }
            >
              <option value="light">Clean White &amp; Blue (Default)</option>
              <option value="soft-blue">Soft Blue Workspace</option>
            </select>
          </label>
        </div>

        <div className="rr-card">
          <h3>Chat Preferences</h3>
          <label className="rr-toggle-row">
            <input
              type="checkbox"
              checked={preferences.enterToSend}
              onChange={(e) =>
                onUpdatePreferences({
                  ...preferences,
                  enterToSend: e.target.checked,
                })
              }
            />
            <span>Press Enter to send message (Shift+Enter for new line)</span>
          </label>
          <label className="rr-toggle-row">
            <input
              type="checkbox"
              checked={preferences.showTimestamps}
              onChange={(e) =>
                onUpdatePreferences({
                  ...preferences,
                  showTimestamps: e.target.checked,
                })
              }
            />
            <span>Display message timestamps</span>
          </label>
        </div>

        <div className="rr-card">
          <h3>Backend Model &amp; API Configuration</h3>
          <p className="rr-muted-note">
            AI provider credentials and model allowlists are managed securely on
            the FastAPI backend. No API keys are stored or exposed in the
            browser.
          </p>
          <dl className="rr-status-dl">
            <div>
              <dt>Service Status</dt>
              <dd>{statusInfo?.status ?? "checking..."}</dd>
            </div>
            <div>
              <dt>Provider Configured</dt>
              <dd>{statusInfo?.provider_configured ? "Yes (Backend)" : "No"}</dd>
            </div>
            <div>
              <dt>RAG Pipeline</dt>
              <dd>{statusInfo?.rag_enabled ? "Enabled (pgvector)" : "Disabled"}</dd>
            </div>
          </dl>
        </div>
      </div>

      <div className="rr-card rr-mt-16">
        <h3>Knowledge Base &amp; Document Lifecycle</h3>
        {!token ? (
          <div className="rr-inline-notice">
            <span>Sign in as an administrator to upload or manage documents.</span>
            <button
              type="button"
              className="rr-btn-primary"
              onClick={onRequireLogin}
            >
              Sign in
            </button>
          </div>
        ) : !isAdmin ? (
          <p className="rr-muted-note">
            You are signed in as a standard user ({user?.email}). Document
            ingestion and lifecycle management require administrator permissions.
          </p>
        ) : (
          <>
            <form onSubmit={handleUpload} className="rr-upload-form">
              <input
                type="text"
                placeholder="Document title (e.g. Towing Policy)"
                value={uploadTitle}
                onChange={(e) => setUploadTitle(e.target.value)}
                required
              />
              <input
                type="text"
                placeholder="Access scope (e.g. user,admin)"
                value={uploadScope}
                onChange={(e) => setUploadScope(e.target.value)}
                required
              />
              <input
                type="file"
                accept=".pdf,.docx"
                onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
                required
              />
              <button type="submit" className="rr-btn-primary">
                Upload &amp; Index
              </button>
            </form>
            {uploadStatus && <p className="rr-muted-note">{uploadStatus}</p>}
            <AdminDocumentManager key={docRefreshKey} token={token} />
          </>
        )}
      </div>
    </section>
  );
};

export const AboutPanel: React.FC = () => (
  <section className="rr-page-panel" aria-label="About Road Rescue AI Assistant">
    <div className="rr-page-header">
      <div>
        <h2>About Road Rescue AI Assistant</h2>
        <p>
          Standalone AI roadside support workspace designed for grounded answers,
          citation transparency, and future Road Rescue integration.
        </p>
      </div>
    </div>

    <div className="rr-settings-grid">
      <div className="rr-card">
        <h3>Assistant Capabilities</h3>
        <ul className="rr-bullet-list">
          <li>Real-time SSE streaming responses via LiteLLM &amp; Gemini.</li>
          <li>Permission-filtered RAG retrieval with document page citations.</li>
          <li>Persistent multi-turn conversation history per user account.</li>
          <li>Explicit user confirmation before executing support actions.</li>
        </ul>
      </div>

      <div className="rr-card">
        <h3>Technology Stack</h3>
        <ul className="rr-bullet-list">
          <li>Frontend: React 18, TypeScript, Vite</li>
          <li>Backend: FastAPI, SQLAlchemy (Async), Alembic</li>
          <li>AI &amp; RAG: LiteLLM, FastEmbed (BAAI/bge-small-en-v1.5), pgvector</li>
          <li>Infrastructure: PostgreSQL 16, Redis 7, Docker &amp; Nginx</li>
        </ul>
      </div>

      <div className="rr-card">
        <h3>Privacy &amp; Security</h3>
        <ul className="rr-bullet-list">
          <li>JWT authentication and role-based document access controls.</li>
          <li>Conversation ownership isolation between users.</li>
          <li>Server-side secret management with automated log redaction.</li>
          <li>Bounded uploads and sanitized Markdown rendering.</li>
        </ul>
      </div>
    </div>
  </section>
);

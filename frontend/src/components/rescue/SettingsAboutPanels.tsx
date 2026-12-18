import React, { useEffect, useState } from "react";
import { ApiError, chatApi } from "../../services/chatApi";
import type { ChatStatusResponse, SystemPromptConfig, UserProfile } from "../../types/chat";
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
  const [promptCfg, setPromptCfg] = useState<SystemPromptConfig | null>(null);
  const [promptSaveMsg, setPromptSaveMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!token || !isAdmin) return;
    chatApi
      .getAgentPrompt(token)
      .then(setPromptCfg)
      .catch(() => {
        // Non-blocking
      });
  }, [token, isAdmin]);

  const handleSavePrompt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !promptCfg) return;
    setPromptSaveMsg("Saving system prompt...");
    try {
      const updated = await chatApi.updateAgentPrompt(token, {
        name: promptCfg.name,
        identity: promptCfg.identity,
        personality: promptCfg.personality,
        capabilities: promptCfg.capabilities,
        execution_policy: promptCfg.execution_policy,
        security_policy: promptCfg.security_policy,
        response_format: promptCfg.response_format,
        max_iterations: promptCfg.max_iterations,
      });
      setPromptCfg(updated);
      setPromptSaveMsg(`Saved System Prompt v${updated.version}.`);
    } catch (err) {
      setPromptSaveMsg(
        err instanceof ApiError ? err.message : "Failed to save system prompt."
      );
    }
  };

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

      {token && isAdmin && promptCfg && (
        <div className="rr-card rr-mt-16">
          <h3>Agent System Prompt Configuration (v{promptCfg.version})</h3>
          <p className="rr-muted-note">
            Centralized, versioned prompt configuration for autonomous Road Rescue tool execution.
          </p>
          <form onSubmit={handleSavePrompt} className="modal-form">
            <label>
              Assistant Identity
              <textarea
                rows={2}
                value={promptCfg.identity}
                onChange={(e) =>
                  setPromptCfg({ ...promptCfg, identity: e.target.value })
                }
                required
              />
            </label>
            <label>
              Execution Policy
              <textarea
                rows={3}
                value={promptCfg.execution_policy}
                onChange={(e) =>
                  setPromptCfg({ ...promptCfg, execution_policy: e.target.value })
                }
                required
              />
            </label>
            <label>
              Max Iterations (1–12)
              <input
                type="number"
                min={1}
                max={12}
                value={promptCfg.max_iterations}
                onChange={(e) =>
                  setPromptCfg({
                    ...promptCfg,
                    max_iterations: Number(e.target.value) || 6,
                  })
                }
              />
            </label>
            <button type="submit" className="rr-btn-primary">
              Save Prompt Version
            </button>
            {promptSaveMsg && <p className="rr-muted-note">{promptSaveMsg}</p>}
          </form>
        </div>
      )}
    </section>
  );
};

export const AboutPanel: React.FC = () => (
  <section className="rr-page-panel" aria-label="About Road Rescue AI Assistant">
    <div className="rr-page-header rr-about-hero">
      <div>
        <h2>About Road Rescue AI Assistant</h2>
        <p>
          Your intelligent roadside assistance companion, ready to help you
          understand vehicle problems and find the right support when you need
          it.
        </p>
      </div>
    </div>

    <div className="rr-about-grid">
      <article className="rr-card rr-about-card">
        <div className="rr-about-icon" aria-hidden="true">
          🚗
        </div>
        <h3>What We Do</h3>
        <p>
          Help users understand vehicle issues, roadside problems and possible
          solutions through conversational assistance.
        </p>
      </article>

      <article className="rr-card rr-about-card">
        <div className="rr-about-icon" aria-hidden="true">
          🧭
        </div>
        <h3>How We Help</h3>
        <p>
          Provide clear guidance, answer questions and help users identify
          appropriate roadside support.
        </p>
      </article>

      <article className="rr-card rr-about-card">
        <div className="rr-about-icon" aria-hidden="true">
          📘
        </div>
        <h3>Reliable Information</h3>
        <p>
          Provide answers based on available approved information and show
          supporting references when available.
        </p>
      </article>

      <article className="rr-card rr-about-card">
        <div className="rr-about-icon" aria-hidden="true">
          💬
        </div>
        <h3>User First</h3>
        <p>
          Make roadside assistance information easier to understand through
          simple, friendly conversations.
        </p>
      </article>
    </div>

    <article className="rr-card rr-about-purpose rr-mt-16">
      <div className="rr-about-purpose-row">
        <div className="rr-about-icon purpose" aria-hidden="true">
          🛡️
        </div>
        <div>
          <h3>Our Purpose</h3>
          <p>
            To make roadside assistance information accessible, understandable
            and convenient, helping drivers make informed decisions when
            unexpected vehicle problems occur.
          </p>
        </div>
      </div>
    </article>
  </section>
);

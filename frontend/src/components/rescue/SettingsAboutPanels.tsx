import React, { useEffect, useState } from "react";
import { ApiError, chatApi } from "../../services/chatApi";
import type {
  ChatMemorySettings,
  ChatStatusResponse,
  MemoryMonitoringStats,
  SystemPromptConfig,
  UserProfile,
} from "../../types/chat";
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
  const [memoryCfg, setMemoryCfg] = useState<ChatMemorySettings | null>(null);
  const [memoryStats, setMemoryStats] = useState<MemoryMonitoringStats | null>(null);
  const [memorySaveMsg, setMemorySaveMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!token || !isAdmin) return;
    chatApi
      .getAgentPrompt(token)
      .then(setPromptCfg)
      .catch(() => {
        // Non-blocking
      });
    chatApi
      .getMemorySettings(token)
      .then((res) => {
        setMemoryCfg(res.settings);
        setMemoryStats(res.monitoring);
      })
      .catch(() => {
        // Non-blocking
      });
  }, [token, isAdmin]);

  const handleSaveMemorySettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !memoryCfg) return;
    setMemorySaveMsg("Saving chat history & memory settings...");
    try {
      const res = await chatApi.updateMemorySettings(token, {
        redis_memory_enabled: memoryCfg.redis_memory_enabled,
        redis_inactivity_timeout_minutes: memoryCfg.redis_inactivity_timeout_minutes,
        max_cached_messages: memoryCfg.max_cached_messages,
        summary_ttl_minutes: memoryCfg.summary_ttl_minutes,
        task_state_ttl_minutes: memoryCfg.task_state_ttl_minutes,
        pending_action_ttl_minutes: memoryCfg.pending_action_ttl_minutes,
        pg_permanent_history_enabled: memoryCfg.pg_permanent_history_enabled,
        pg_auto_persistence_enabled: memoryCfg.pg_auto_persistence_enabled,
        pg_restoration_enabled: memoryCfg.pg_restoration_enabled,
        pg_retention_days: memoryCfg.pg_retention_days,
        restore_previous_conversation: memoryCfg.restore_previous_conversation,
        show_previous_conversations: memoryCfg.show_previous_conversations,
        max_conversations_displayed: memoryCfg.max_conversations_displayed,
        allow_new_conversation: memoryCfg.allow_new_conversation,
      });
      setMemoryCfg(res.settings);
      setMemoryStats(res.monitoring);
      setMemorySaveMsg(`Saved Chat Memory Settings v${res.settings.version}.`);
    } catch (err) {
      setMemorySaveMsg(
        err instanceof ApiError ? err.message : "Failed to save memory settings."
      );
    }
  };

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

      {token && isAdmin && memoryCfg && (
        <div className="rr-card rr-mt-16" aria-label="Chat History and Memory Settings">
          <h3>Chat History &amp; Memory Settings (v{memoryCfg.version})</h3>
          <p className="rr-muted-note">
            Configure Redis inactivity caching, PostgreSQL durable restoration, and conversation display behavior across all workers.
          </p>

          {memoryStats && (
            <dl className="rr-status-dl">
              <div>
                <dt>Redis Connection</dt>
                <dd>{memoryStats.redis_status}</dd>
              </div>
              <div>
                <dt>Current Redis Timeout</dt>
                <dd>{memoryCfg.redis_inactivity_timeout_minutes} min</dd>
              </div>
              <div>
                <dt>Max Cached Messages</dt>
                <dd>{memoryCfg.max_cached_messages}</dd>
              </div>
              <div>
                <dt>PostgreSQL Persistence</dt>
                <dd>{memoryCfg.pg_auto_persistence_enabled ? "Enabled" : "Disabled"}</dd>
              </div>
              <div>
                <dt>PostgreSQL Restoration</dt>
                <dd>{memoryCfg.pg_restoration_enabled ? "Enabled" : "Disabled"}</dd>
              </div>
              <div>
                <dt>Active Cached Conversations</dt>
                <dd>{memoryStats.active_cached_conversations}</dd>
              </div>
              <div>
                <dt>Persisted Conversations</dt>
                <dd>{memoryStats.persisted_conversations}</dd>
              </div>
              <div>
                <dt>Cache Expirations / Restorations</dt>
                <dd>
                  {memoryStats.cache_expiration_events} / {memoryStats.pg_restoration_events}
                </dd>
              </div>
              <div>
                <dt>Last Successful Persistence</dt>
                <dd>{memoryStats.last_successful_persistence_at || "None recorded yet"}</dd>
              </div>
            </dl>
          )}

          <form onSubmit={handleSaveMemorySettings} className="modal-form rr-mt-16">
            <label className="rr-toggle-row">
              <input
                type="checkbox"
                checked={memoryCfg.redis_memory_enabled}
                onChange={(e) =>
                  setMemoryCfg({ ...memoryCfg, redis_memory_enabled: e.target.checked })
                }
              />
              <span>Enable Redis conversation memory (short-term sliding cache)</span>
            </label>
            <label>
              Redis Inactivity Timeout (minutes, 1–1440) — Refreshed on each valid user turn
              <input
                type="number"
                min={1}
                max={1440}
                value={memoryCfg.redis_inactivity_timeout_minutes}
                onChange={(e) =>
                  setMemoryCfg({
                    ...memoryCfg,
                    redis_inactivity_timeout_minutes: Number(e.target.value) || 30,
                  })
                }
              />
            </label>
            <label>
              Maximum Cached Messages (4–100) — Maximum recent messages retained in Redis per session
              <input
                type="number"
                min={4}
                max={100}
                value={memoryCfg.max_cached_messages}
                onChange={(e) =>
                  setMemoryCfg({
                    ...memoryCfg,
                    max_cached_messages: Number(e.target.value) || 20,
                  })
                }
              />
            </label>
            <label>
              Conversation Summary TTL (minutes, 5–2880) — Retention for rolling conversation summaries
              <input
                type="number"
                min={5}
                max={2880}
                value={memoryCfg.summary_ttl_minutes}
                onChange={(e) =>
                  setMemoryCfg({
                    ...memoryCfg,
                    summary_ttl_minutes: Number(e.target.value) || 60,
                  })
                }
              />
            </label>
            <label>
              Agent Task-State TTL (minutes, 1–1440) — Retention for recent tool execution status
              <input
                type="number"
                min={1}
                max={1440}
                value={memoryCfg.task_state_ttl_minutes}
                onChange={(e) =>
                  setMemoryCfg({
                    ...memoryCfg,
                    task_state_ttl_minutes: Number(e.target.value) || 30,
                  })
                }
              />
            </label>
            <label>
              Pending Confirmation TTL (minutes, 1–120) — Expiry window for staged confirmation actions
              <input
                type="number"
                min={1}
                max={120}
                value={memoryCfg.pending_action_ttl_minutes}
                onChange={(e) =>
                  setMemoryCfg({
                    ...memoryCfg,
                    pending_action_ttl_minutes: Number(e.target.value) || 10,
                  })
                }
              />
            </label>
            <label className="rr-toggle-row">
              <input
                type="checkbox"
                checked={memoryCfg.pg_permanent_history_enabled}
                onChange={(e) =>
                  setMemoryCfg({ ...memoryCfg, pg_permanent_history_enabled: e.target.checked })
                }
              />
              <span>Enable permanent PostgreSQL chat history (source of truth)</span>
            </label>
            <label className="rr-toggle-row">
              <input
                type="checkbox"
                checked={memoryCfg.pg_auto_persistence_enabled}
                onChange={(e) =>
                  setMemoryCfg({ ...memoryCfg, pg_auto_persistence_enabled: e.target.checked })
                }
              />
              <span>Enable automatic message persistence immediately on each turn</span>
            </label>
            <label className="rr-toggle-row">
              <input
                type="checkbox"
                checked={memoryCfg.pg_restoration_enabled}
                onChange={(e) =>
                  setMemoryCfg({ ...memoryCfg, pg_restoration_enabled: e.target.checked })
                }
              />
              <span>Enable automatic restoration from PostgreSQL when Redis expires</span>
            </label>
            <label>
              Permanent History Retention (days, blank = unlimited)
              <input
                type="number"
                min={1}
                max={3650}
                placeholder="Unlimited"
                value={memoryCfg.pg_retention_days ?? ""}
                onChange={(e) =>
                  setMemoryCfg({
                    ...memoryCfg,
                    pg_retention_days: e.target.value ? Number(e.target.value) : null,
                  })
                }
              />
            </label>
            <label className="rr-toggle-row">
              <input
                type="checkbox"
                checked={memoryCfg.restore_previous_conversation}
                onChange={(e) =>
                  setMemoryCfg({ ...memoryCfg, restore_previous_conversation: e.target.checked })
                }
              />
              <span>Restore previous conversation context when returning</span>
            </label>
            <label className="rr-toggle-row">
              <input
                type="checkbox"
                checked={memoryCfg.show_previous_conversations}
                onChange={(e) =>
                  setMemoryCfg({ ...memoryCfg, show_previous_conversations: e.target.checked })
                }
              />
              <span>Show previous conversations in Chat History</span>
            </label>
            <label>
              Maximum Conversations Displayed (1–100)
              <input
                type="number"
                min={1}
                max={100}
                value={memoryCfg.max_conversations_displayed}
                onChange={(e) =>
                  setMemoryCfg({
                    ...memoryCfg,
                    max_conversations_displayed: Number(e.target.value) || 20,
                  })
                }
              />
            </label>
            <label className="rr-toggle-row">
              <input
                type="checkbox"
                checked={memoryCfg.allow_new_conversation}
                onChange={(e) =>
                  setMemoryCfg({ ...memoryCfg, allow_new_conversation: e.target.checked })
                }
              />
              <span>Allow starting a new conversation</span>
            </label>
            <button type="submit" className="rr-btn-primary">
              Save Memory Settings
            </button>
            {memorySaveMsg && <p className="rr-muted-note">{memorySaveMsg}</p>}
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

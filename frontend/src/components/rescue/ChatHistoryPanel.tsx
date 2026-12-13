import React, { useState } from "react";
import type { ConversationSummary } from "../../types/chat";

interface ChatHistoryPanelProps {
  conversations: ConversationSummary[];
  activeConversationId: string | null;
  isAuthenticated: boolean;
  onSelectConversation: (id: string) => void;
  onNewChat: () => void;
  onRenameConversation: (id: string, title: string) => Promise<void>;
  onDeleteConversation: (id: string) => Promise<void>;
  onRequireLogin: () => void;
}

function formatDateTime(iso?: string | null): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString([], {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export const ChatHistoryPanel: React.FC<ChatHistoryPanelProps> = ({
  conversations,
  activeConversationId,
  isAuthenticated,
  onSelectConversation,
  onNewChat,
  onRenameConversation,
  onDeleteConversation,
  onRequireLogin,
}) => {
  const [search, setSearch] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const filtered = conversations.filter((c) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      c.title.toLowerCase().includes(q) ||
      (c.last_message_preview ?? "").toLowerCase().includes(q)
    );
  });

  if (!isAuthenticated) {
    return (
      <section className="rr-page-panel">
        <div className="rr-empty-state">
          <h3>Sign in to view your Chat History</h3>
          <p>
            Your Road Rescue conversations are stored securely per account and
            can be resumed at any time.
          </p>
          <button
            type="button"
            className="rr-btn-primary"
            onClick={onRequireLogin}
          >
            Sign in
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="rr-page-panel" aria-label="Chat History">
      <div className="rr-page-header">
        <div>
          <h2>Chat History</h2>
          <p>Search, resume, rename, or remove your saved conversations.</p>
        </div>
        <button type="button" className="rr-btn-primary" onClick={onNewChat}>
          + New Chat
        </button>
      </div>

      <div className="rr-history-toolbar">
        <input
          type="search"
          className="rr-search-input"
          placeholder="Search conversations by title or message..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search conversations"
        />
      </div>

      {filtered.length === 0 ? (
        <div className="rr-empty-state">
          <h3>No conversations found</h3>
          <p>
            {search.trim()
              ? "Try a different search term or start a new conversation."
              : "Start a new Road Rescue chat to see your history here."}
          </p>
          <button type="button" className="rr-btn-outline" onClick={onNewChat}>
            Start New Chat
          </button>
        </div>
      ) : (
        <div className="rr-history-list">
          {filtered.map((conv) => (
            <div
              key={conv.id}
              className={`rr-history-card ${
                activeConversationId === conv.id ? "active" : ""
              }`}
            >
              {editingId === conv.id ? (
                <form
                  className="rr-rename-row"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    if (!draftTitle.trim()) return;
                    await onRenameConversation(conv.id, draftTitle.trim());
                    setEditingId(null);
                  }}
                >
                  <input
                    type="text"
                    value={draftTitle}
                    onChange={(e) => setDraftTitle(e.target.value)}
                    aria-label="Conversation title"
                    autoFocus
                  />
                  <button type="submit" className="rr-btn-primary">
                    Save
                  </button>
                  <button
                    type="button"
                    className="rr-btn-outline"
                    onClick={() => setEditingId(null)}
                  >
                    Cancel
                  </button>
                </form>
              ) : (
                <>
                  <button
                    type="button"
                    className="rr-history-select"
                    onClick={() => onSelectConversation(conv.id)}
                  >
                    <div className="rr-history-title-row">
                      <strong>{conv.title}</strong>
                      <span className="rr-history-time">
                        {formatDateTime(conv.last_message_at || conv.updated_at)}
                      </span>
                    </div>
                    <p className="rr-history-preview">
                      {conv.last_message_preview || `${conv.message_count} messages`}
                    </p>
                  </button>

                  <div className="rr-history-actions">
                    <button
                      type="button"
                      className="rr-btn-ghost"
                      onClick={() => {
                        setEditingId(conv.id);
                        setDraftTitle(conv.title);
                      }}
                    >
                      Rename
                    </button>
                    {confirmDeleteId === conv.id ? (
                      <>
                        <button
                          type="button"
                          className="rr-btn-danger"
                          onClick={async () => {
                            await onDeleteConversation(conv.id);
                            setConfirmDeleteId(null);
                          }}
                        >
                          Confirm Delete
                        </button>
                        <button
                          type="button"
                          className="rr-btn-ghost"
                          onClick={() => setConfirmDeleteId(null)}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="rr-btn-ghost danger"
                        onClick={() => setConfirmDeleteId(conv.id)}
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
};

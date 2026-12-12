import React, { useState } from "react";
import type { ConversationSummary, UserProfile } from "../../types/chat";

interface ChatSidebarProps {
  user: UserProfile | null;
  conversations: ConversationSummary[];
  activeConversationId: string | null;
  unreadConversationIds: Set<string>;
  onSelectConversation: (conversationId: string) => void;
  onRenameConversation: (conversationId: string, newTitle: string) => Promise<void>;
  onDeleteConversation: (conversationId: string) => void;
  onNewConversation: () => void;
}

function formatSidebarTime(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const isToday = date.toDateString() === now.toDateString();
  if (isToday) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString([], { month: "short", day: "numeric" });
}

export const ChatSidebar: React.FC<ChatSidebarProps> = ({
  user,
  conversations,
  activeConversationId,
  unreadConversationIds,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onNewConversation,
}) => {
  const [searchQuery, setSearchQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");

  const filtered = conversations.filter((c) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      c.title.toLowerCase().includes(q) ||
      (c.last_message_preview ?? "").toLowerCase().includes(q)
    );
  });

  const startRename = (convo: ConversationSummary) => {
    setEditingId(convo.id);
    setEditingTitle(convo.title);
  };

  const commitRename = async (conversationId: string) => {
    const trimmed = editingTitle.trim();
    if (trimmed) {
      await onRenameConversation(conversationId, trimmed);
    }
    setEditingId(null);
  };

  return (
    <aside className="wa-sidebar" aria-label="Conversation history">
      <div className="wa-sidebar-profile">
        <div className="wa-profile-left">
          <div className="wa-avatar wa-avatar-assistant" aria-hidden="true">
            AI
          </div>
          <div className="wa-profile-info">
            <div className="wa-profile-name">Aegis AI</div>
            <div className="wa-profile-sub">
              {user ? user.full_name : "Guest"}
            </div>
          </div>
        </div>
        <button
          type="button"
          className="wa-new-chat-btn"
          onClick={onNewConversation}
          aria-label="Start new conversation"
          title="New chat"
        >
          + New
        </button>
      </div>

      <div className="wa-search-bar">
        <input
          type="search"
          className="wa-search-input"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search conversations..."
          aria-label="Search conversations"
        />
      </div>

      <div className="wa-chat-list-scroll">
        {filtered.length === 0 ? (
          <div className="wa-history-empty">
            {conversations.length === 0
              ? "No conversations yet. Start a new chat!"
              : "No conversations match your search."}
          </div>
        ) : (
          <ul className="wa-history-list">
            {filtered.map((convo) => {
              const isActive = convo.id === activeConversationId;
              const isUnread = unreadConversationIds.has(convo.id);
              const isEditing = editingId === convo.id;
              const timeLabel = formatSidebarTime(
                convo.last_message_at || convo.updated_at
              );

              return (
                <li
                  key={convo.id}
                  className={`wa-history-item ${isActive ? "active" : ""}`}
                >
                  {isEditing ? (
                    <form
                      className="wa-rename-form"
                      onSubmit={(e) => {
                        e.preventDefault();
                        commitRename(convo.id);
                      }}
                    >
                      <input
                        type="text"
                        className="wa-rename-input"
                        value={editingTitle}
                        onChange={(e) => setEditingTitle(e.target.value)}
                        aria-label="Rename conversation title"
                        autoFocus
                        maxLength={200}
                      />
                      <button type="submit" className="wa-rename-save">
                        Save
                      </button>
                      <button
                        type="button"
                        className="wa-rename-cancel"
                        onClick={() => setEditingId(null)}
                      >
                        Cancel
                      </button>
                    </form>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="wa-history-select"
                        onClick={() => onSelectConversation(convo.id)}
                      >
                        <div className="wa-history-avatar" aria-hidden="true">
                          AI
                        </div>
                        <div className="wa-history-main">
                          <div className="wa-history-top-row">
                            <span className="wa-history-title">{convo.title}</span>
                            <span className="wa-history-time">{timeLabel}</span>
                          </div>
                          <div className="wa-history-bottom-row">
                            <span className="wa-history-preview">
                              {convo.last_message_preview ||
                                `${convo.message_count} messages`}
                            </span>
                            {isUnread && (
                              <span
                                className="wa-unread-badge"
                                aria-label="Unread reply"
                              />
                            )}
                          </div>
                        </div>
                      </button>
                      <div className="wa-history-actions">
                        <button
                          type="button"
                          className="wa-item-action-btn"
                          onClick={() => startRename(convo)}
                          aria-label={`Rename conversation ${convo.title}`}
                          title="Rename"
                        >
                          ✎
                        </button>
                        <button
                          type="button"
                          className="wa-item-action-btn danger"
                          onClick={() => onDeleteConversation(convo.id)}
                          aria-label={`Delete conversation ${convo.title}`}
                          title="Delete"
                        >
                          ×
                        </button>
                      </div>
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </aside>
  );
};

import React, { useEffect, useRef, useState } from "react";
import { ApiError, chatApi } from "../../services/chatApi";
import type {
  ChatMessage,
  ConversationSummary,
  RouteKey,
  UserProfile,
} from "../../types/chat";
import { ChatHeader } from "./ChatHeader";
import { ChatSidebar } from "./ChatSidebar";
import { MessageBubble } from "./MessageBubble";
import { WelcomeScreen } from "./WelcomeScreen";

interface ChatPanelProps {
  token: string | null;
  user?: UserProfile | null;
  isOpen: boolean;
  onClose: () => void;
  onNavigate: (routeKey: RouteKey) => void;
  onRequireLogin: () => void;
}

const DEFAULT_ALLOWED_ROUTES = new Set<string>([
  "dashboard",
  "my_requests",
  "reports",
  "help_center",
  "settings",
]);

export const ChatPanel: React.FC<ChatPanelProps> = ({
  token,
  user = null,
  isOpen,
  onClose,
  onNavigate,
  onRequireLogin,
}) => {
  const [status, setStatus] = useState<"online" | "degraded" | "offline">("online");
  const [allowedRouteKeys, setAllowedRouteKeys] = useState<Set<string>>(
    DEFAULT_ALLOWED_ROUTES
  );
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [unreadConversationIds, setUnreadConversationIds] = useState<Set<string>>(
    () => new Set()
  );
  const [mobileView, setMobileView] = useState<"list" | "chat">("chat");
  const [inputValue, setInputValue] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isUploadingDoc, setIsUploadingDoc] = useState(false);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [confirmingActionId, setConfirmingActionId] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [lastFailedPrompt, setLastFailedPrompt] = useState<string | null>(null);

  const listEndRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    chatApi
      .getStatus()
      .then((res) => {
        if (cancelled) return;
        setStatus(res.status);
        if (res.allowed_routes?.length) {
          setAllowedRouteKeys(new Set(res.allowed_routes.map((r) => r.route_key)));
        }
      })
      .catch(() => {
        if (!cancelled) setStatus("offline");
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen || !token) {
      setConversations([]);
      return;
    }
    chatApi
      .listConversations(token)
      .then((list) => {
        setConversations(list);
      })
      .catch(() => {
        // Keep panel usable even if history list fails temporarily
      });
  }, [isOpen, token]);

  useEffect(() => {
    if (isOpen && mobileView === "chat") {
      inputRef.current?.focus();
    }
  }, [isOpen, mobileView]);

  useEffect(() => {
    listEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  if (!isOpen) {
    return null;
  }

  const refreshConversations = async (authToken: string) => {
    try {
      const list = await chatApi.listConversations(authToken);
      setConversations(list);
    } catch {
      // Non-blocking refresh
    }
  };

  const handleStopGeneration = () => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setIsLoading(false);
  };

  const handleSend = async (textToSend?: string) => {
    const content = (textToSend ?? inputValue).trim();
    if (!content || isLoading) return;

    if (!token) {
      setErrorBanner("Please sign in to use the AI Assistant.");
      onRequireLogin();
      return;
    }

    setErrorBanner(null);
    setUploadNotice(null);
    setLastFailedPrompt(null);
    if (!textToSend) {
      setInputValue("");
    }

    const tempUserId = `local-user-${Date.now()}`;
    const tempAssistantId = `local-assistant-${Date.now()}`;
    const targetConversationId = activeConversationId;
    const nowIso = new Date().toISOString();

    const tempUserMsg: ChatMessage = {
      id: tempUserId,
      role: "user",
      content,
      status: "completed",
      clientStatus: "sending",
      sources: [],
      created_at: nowIso,
    };
    const tempAssistantMsg: ChatMessage = {
      id: tempAssistantId,
      role: "assistant",
      content: "",
      status: "streaming",
      sources: [],
      created_at: nowIso,
    };

    setMessages((prev) => [...prev, tempUserMsg, tempAssistantMsg]);
    setMobileView("chat");
    setIsLoading(true);

    const controller = new AbortController();
    abortControllerRef.current = controller;
    let streamErrorOccurred = false;

    try {
      await chatApi.sendMessageStream(
        token,
        content,
        targetConversationId,
        {
          onMeta: (meta) => {
            setActiveConversationId(meta.conversation_id);
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id === tempUserId) {
                  return { ...m, clientStatus: "sent" as const };
                }
                if (m.id === tempAssistantId) {
                  return { ...m, sources: meta.sources || [] };
                }
                return m;
              })
            );
          },
          onDelta: (delta) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId ? { ...m, content: m.content + delta } : m
              )
            );
          },
          onDone: (donePayload) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? {
                      ...m,
                      id: donePayload.message_id,
                      status: "completed",
                      suggested_navigation: donePayload.suggested_navigation ?? null,
                      pending_action: donePayload.pending_action ?? null,
                    }
                  : m
              )
            );
          },
          onError: (errPayload) => {
            streamErrorOccurred = true;
            setErrorBanner(
              errPayload.detail || "The assistant is temporarily unavailable."
            );
            setLastFailedPrompt(content);
            setMessages((prev) =>
              prev
                .map((m) =>
                  m.id === tempUserId ? { ...m, clientStatus: "error" as const } : m
                )
                .filter((m) => !(m.id === tempAssistantId && !m.content.trim()))
            );
          },
        },
        controller.signal
      );

      if (!streamErrorOccurred) {
        await refreshConversations(token);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setMessages((prev) =>
          prev
            .map((m) => {
              if (m.id === tempUserId) {
                return { ...m, clientStatus: "sent" as const };
              }
              if (m.id === tempAssistantId) {
                return { ...m, status: "cancelled" };
              }
              return m;
            })
            .filter((m) => !(m.id === tempAssistantId && !m.content.trim()))
        );
        setErrorBanner("Generation stopped.");
        await refreshConversations(token);
        return;
      }
      setMessages((prev) =>
        prev
          .map((m) =>
            m.id === tempUserId ? { ...m, clientStatus: "error" as const } : m
          )
          .filter((m) => !(m.id === tempAssistantId && !m.content.trim()))
      );
      const msg =
        err instanceof ApiError
          ? err.message
          : "The assistant is temporarily unavailable.";
      setErrorBanner(msg);
      setLastFailedPrompt(content);
      if (err instanceof ApiError && err.status === 401) {
        onRequireLogin();
      }
    } finally {
      abortControllerRef.current = null;
      setIsLoading(false);
    }
  };

  const handleAttachmentSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    const lower = file.name.toLowerCase();
    if (!lower.endsWith(".pdf") && !lower.endsWith(".docx")) {
      setErrorBanner("Only approved .pdf and .docx documents can be attached.");
      return;
    }

    if (!token) {
      setErrorBanner("Please sign in before attaching documents.");
      onRequireLogin();
      return;
    }

    const canManageDocs =
      user?.roles.includes("admin") || user?.permissions.includes("documents:manage");
    if (!canManageDocs) {
      setErrorBanner(
        "Only administrators can upload and index documents into the knowledge base."
      );
      return;
    }

    setErrorBanner(null);
    setUploadNotice(null);
    setIsUploadingDoc(true);
    try {
      const title = file.name.replace(/\.(pdf|docx)$/i, "");
      const res = await chatApi.ingestDocument(token, file, title, "user,admin");
      setUploadNotice(
        `Indexed "${res.document.title}" v${res.document.version} (${res.chunks_created} chunks). You can now ask questions about it.`
      );
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError ? err.message : "Document upload failed."
      );
    } finally {
      setIsUploadingDoc(false);
    }
  };

  const handleNewConversation = () => {
    setActiveConversationId(null);
    setMessages([]);
    setErrorBanner(null);
    setUploadNotice(null);
    setLastFailedPrompt(null);
    setMobileView("chat");
    inputRef.current?.focus();
  };

  const handleClearConversation = async () => {
    if (token && activeConversationId) {
      try {
        await chatApi.deleteConversation(token, activeConversationId);
        await refreshConversations(token);
      } catch (err) {
        if (err instanceof ApiError) {
          setErrorBanner(err.message);
          return;
        }
      }
    }
    handleNewConversation();
  };

  const handleSelectConversation = async (conversationId: string) => {
    if (!token) return;
    setErrorBanner(null);
    setUploadNotice(null);
    try {
      const detail = await chatApi.getConversation(token, conversationId);
      setActiveConversationId(detail.id);
      setMessages(
        detail.messages.map((m) => ({
          ...m,
          clientStatus: m.role === "user" ? "sent" : undefined,
        }))
      );
      setUnreadConversationIds((prev) => {
        if (!prev.has(conversationId)) return prev;
        const next = new Set(prev);
        next.delete(conversationId);
        return next;
      });
      setMobileView("chat");
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError ? err.message : "Failed to load conversation."
      );
    }
  };

  const handleRenameConversation = async (
    conversationId: string,
    newTitle: string
  ) => {
    if (!token) return;
    try {
      const updated = await chatApi.renameConversation(
        token,
        conversationId,
        newTitle
      );
      setConversations((prev) =>
        prev.map((c) => (c.id === conversationId ? updated : c))
      );
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError ? err.message : "Unable to rename conversation."
      );
    }
  };

  const handleDeleteConversation = async (conversationId: string) => {
    if (!token) return;
    try {
      await chatApi.deleteConversation(token, conversationId);
      if (activeConversationId === conversationId) {
        handleNewConversation();
      }
      await refreshConversations(token);
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError ? err.message : "Unable to delete conversation."
      );
    }
  };

  const handleFeedback = async (
    messageId: string,
    feedback: "helpful" | "not_helpful"
  ) => {
    if (!token) return;
    try {
      await chatApi.submitFeedback(token, messageId, feedback);
      setMessages((prev) =>
        prev.map((m) => (m.id === messageId ? { ...m, feedback } : m))
      );
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError ? err.message : "Could not save feedback."
      );
    }
  };

  const handleConfirmAction = async (actionId: string, confirm: boolean) => {
    if (!token) return;
    setConfirmingActionId(actionId);
    setErrorBanner(null);
    try {
      const res = await chatApi.confirmAction(token, actionId, confirm);
      setMessages((prev) =>
        prev.map((m) =>
          m.pending_action?.action_id === actionId
            ? {
                ...m,
                pending_action: { ...m.pending_action, status: res.status },
                actionResultMessage: res.message,
              }
            : m
        )
      );
    } catch (err) {
      setErrorBanner(
        err instanceof ApiError
          ? err.message
          : "Action could not be completed. Please retry."
      );
    } finally {
      setConfirmingActionId(null);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const activeTitle =
    conversations.find((c) => c.id === activeConversationId)?.title ||
    "Aegis AI Assistant";

  return (
    <section
      className={`wa-shell ${mobileView === "list" ? "wa-mobile-list" : "wa-mobile-chat"}`}
      role="dialog"
      aria-label="AI Assistant panel"
      aria-modal="false"
    >
      <ChatSidebar
        user={user}
        conversations={conversations}
        activeConversationId={activeConversationId}
        unreadConversationIds={unreadConversationIds}
        onSelectConversation={handleSelectConversation}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={handleDeleteConversation}
        onNewConversation={handleNewConversation}
      />

      <div className="wa-main">
        <ChatHeader
          title={activeTitle}
          status={status}
          isTyping={isLoading}
          showBackButton={true}
          onBackToList={() => setMobileView("list")}
          onNewConversation={handleNewConversation}
          onClearConversation={handleClearConversation}
          canClear={messages.length > 0 || activeConversationId !== null}
          onClose={onClose}
        />

        <div className="wa-messages-area" role="log" aria-live="polite">
          {messages.length === 0 && !isLoading ? (
            <WelcomeScreen onSelectPrompt={(q) => handleSend(q)} disabled={isLoading} />
          ) : (
            messages
              .filter((msg) => !(msg.status === "streaming" && !msg.content))
              .map((msg) => (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  allowedRouteKeys={allowedRouteKeys}
                  onNavigate={onNavigate}
                  onFeedback={handleFeedback}
                  onConfirmAction={handleConfirmAction}
                  confirmingActionId={confirmingActionId}
                />
              ))
          )}

          {isLoading && (
            <div className="wa-typing-bubble" aria-label="Assistant is responding">
              <span className="chat-typing-dots">
                <span />
                <span />
                <span />
              </span>
              <span>AI Assistant is typing...</span>
            </div>
          )}

          {uploadNotice && (
            <div className="wa-notice-banner" role="status">
              {uploadNotice}
            </div>
          )}

          {errorBanner && (
            <div className="chat-error-banner" role="alert">
              <span>{errorBanner}</span>
              {lastFailedPrompt && (
                <button
                  type="button"
                  className="chat-retry-btn"
                  onClick={() => handleSend(lastFailedPrompt)}
                >
                  Retry
                </button>
              )}
            </div>
          )}
          <div ref={listEndRef} />
        </div>

        <form
          className="wa-composer"
          onSubmit={(e) => {
            e.preventDefault();
            handleSend();
          }}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx"
            className="wa-hidden-file"
            onChange={handleAttachmentSelected}
            aria-label="Attach PDF or DOCX document"
          />
          <button
            type="button"
            className="wa-attach-btn"
            disabled={isUploadingDoc || isLoading}
            onClick={() => fileInputRef.current?.click()}
            aria-label="Attach PDF or DOCX"
            title="Attach approved PDF or DOCX"
          >
            {isUploadingDoc ? "..." : "📎"}
          </button>

          <textarea
            ref={inputRef}
            className="wa-input"
            rows={1}
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={
              token ? "Type a message..." : "Sign in to start chatting..."
            }
            aria-label="Message input"
            maxLength={8000}
          />

          {isLoading ? (
            <button
              type="button"
              className="wa-stop-btn"
              onClick={handleStopGeneration}
              aria-label="Stop generation"
            >
              Stop
            </button>
          ) : (
            <button
              type="submit"
              className="wa-send-btn"
              disabled={!inputValue.trim()}
              aria-label="Send message"
            >
              Send
            </button>
          )}
        </form>
      </div>
    </section>
  );
};

import React, { useEffect, useRef, useState } from "react";
import { ApiError, chatApi } from "../../services/chatApi";
import type {
  ChatMessage,
  ConversationSummary,
  FrontendActionPayload,
  RouteKey,
  UserProfile,
} from "../../types/chat";
import { QuickQuestionButtons } from "../rescue/QuickQuestionButtons";
import { WelcomeBanner } from "../rescue/WelcomeBanner";
import { ChatComposer } from "./ChatComposer";
import { MessageBubble } from "./MessageBubble";
import { ErrorState, LoadingIndicator } from "./StateViews";

interface ChatPanelProps {
  token: string | null;
  user?: UserProfile | null;
  isOpen?: boolean;
  enterToSend?: boolean;
  showTimestamps?: boolean;
  activeConversationId?: string | null;
  onActiveConversationChange?: (id: string | null) => void;
  onConversationsRefresh?: (list: ConversationSummary[]) => void;
  externalPromptRequest?: { id: number; text: string } | null;
  onClose?: () => void;
  onNavigate: (routeKey: RouteKey) => void;
  onFrontendAction?: (action: FrontendActionPayload) => void;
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
  isOpen = true,
  enterToSend = true,
  showTimestamps = true,
  activeConversationId: controlledConvoId,
  onActiveConversationChange,
  onConversationsRefresh,
  externalPromptRequest = null,
  onNavigate,
  onFrontendAction,
  onRequireLogin,
}) => {
  const [allowedRouteKeys, setAllowedRouteKeys] = useState<Set<string>>(
    DEFAULT_ALLOWED_ROUTES
  );
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [internalConvoId, setInternalConvoId] = useState<string | null>(null);
  const activeConversationId =
    controlledConvoId !== undefined ? controlledConvoId : internalConvoId;

  const setActiveConversationId = (id: string | null) => {
    setInternalConvoId(id);
    onActiveConversationChange?.(id);
  };

  const [inputValue, setInputValue] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [liveProgressLabel, setLiveProgressLabel] = useState<string | null>(null);
  const [isUploadingDoc, setIsUploadingDoc] = useState(false);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [confirmingActionId, setConfirmingActionId] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [lastFailedPrompt, setLastFailedPrompt] = useState<string | null>(null);

  const listEndRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const loadedConvoRef = useRef<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    chatApi
      .getStatus()
      .then((res) => {
        if (cancelled) return;
        if (res.allowed_routes?.length) {
          setAllowedRouteKeys(new Set(res.allowed_routes.map((r) => r.route_key)));
        }
      })
      .catch(() => {
        // Status pill handled by TopNavbar
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  useEffect(() => {
    if (!token) {
      setMessages([]);
      loadedConvoRef.current = null;
      return;
    }
    if (!activeConversationId) {
      if (loadedConvoRef.current !== null) {
        setMessages([]);
        loadedConvoRef.current = null;
      }
      return;
    }
    if (loadedConvoRef.current === activeConversationId) return;

    chatApi
      .getConversation(token, activeConversationId)
      .then((detail) => {
        loadedConvoRef.current = detail.id;
        setMessages(
          detail.messages.map((m) => ({
            ...m,
            clientStatus: m.role === "user" ? "sent" : undefined,
          }))
        );
      })
      .catch((err) => {
        setErrorBanner(
          err instanceof ApiError ? err.message : "Failed to load conversation."
        );
      });
  }, [token, activeConversationId]);

  useEffect(() => {
    if (isOpen) {
      inputRef.current?.focus();
    }
  }, [isOpen]);

  useEffect(() => {
    listEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  useEffect(() => {
    if (externalPromptRequest && externalPromptRequest.text.trim()) {
      void handleSend(externalPromptRequest.text);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalPromptRequest?.id]);

  if (!isOpen) {
    return null;
  }

  const refreshConversations = async (authToken: string) => {
    try {
      const list = await chatApi.listConversations(authToken);
      onConversationsRefresh?.(list);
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
      setErrorBanner("Please sign in to use the Road Rescue AI Assistant.");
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
    setIsLoading(true);
    setLiveProgressLabel(null);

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
            loadedConvoRef.current = meta.conversation_id;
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
          onAgentEvent: (eventName, payload) => {
            setLiveProgressLabel(payload.detail);
            if (eventName.startsWith("tool.") || eventName === "confirmation.required") {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAssistantId
                    ? { ...m, agentSteps: [...(m.agentSteps || []), payload] }
                    : m
                )
              );
            }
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
                      bookingData: donePayload.booking_data ?? null,
                    }
                  : m
              )
            );
            if (donePayload.frontend_action) {
              onFrontendAction?.(donePayload.frontend_action);
            }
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
      setLiveProgressLabel(null);
    }
  };

  const handleFileSelected = async (file: File | null) => {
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

  const userInitials = user?.full_name
    ? user.full_name
        .split(" ")
        .map((p) => p[0])
        .slice(0, 2)
        .join("")
        .toUpperCase()
    : "JD";

  return (
    <section className="rr-chat-workspace" aria-label="Road Rescue Chat Workspace">
      <div className="rr-messages-scroll" role="log" aria-live="polite">
        <div className="rr-workspace-inner">
          <WelcomeBanner userName={user?.full_name} />

          <div className="rr-quick-section">
            <h3 className="rr-section-label">⚡ Quick Questions</h3>
            <QuickQuestionButtons
              onSelectPrompt={(q) => void handleSend(q)}
              disabled={isLoading}
            />
          </div>

          {messages.length > 0 && (
            <div className="rr-messages-list">
              {messages
                .filter((msg) => !(msg.status === "streaming" && !msg.content))
                .map((msg) => (
                  <MessageBubble
                    key={msg.id}
                    message={msg}
                    userInitials={userInitials}
                    allowedRouteKeys={allowedRouteKeys}
                    showTimestamp={showTimestamps}
                    onNavigate={onNavigate}
                    onFeedback={handleFeedback}
                    onConfirmAction={handleConfirmAction}
                    onQuickPrompt={(q) => void handleSend(q)}
                    confirmingActionId={confirmingActionId}
                  />
                ))}
            </div>
          )}

          {isLoading && (
            <LoadingIndicator
              label={liveProgressLabel || "Road Rescue Assistant is thinking..."}
              onStop={handleStopGeneration}
            />
          )}

          <div ref={listEndRef} />
        </div>
      </div>

      {uploadNotice && (
        <div className="rr-notice-banner" role="status">
          <span>{uploadNotice}</span>
          <button
            type="button"
            className="rr-btn-ghost"
            onClick={() => setUploadNotice(null)}
            aria-label="Dismiss notice"
          >
            ×
          </button>
        </div>
      )}

      {errorBanner && (
        <ErrorState
          message={errorBanner}
          onRetry={
            lastFailedPrompt ? () => void handleSend(lastFailedPrompt) : undefined
          }
          onDismiss={() => setErrorBanner(null)}
        />
      )}

      <ChatComposer
        inputValue={inputValue}
        onChangeInput={setInputValue}
        onSend={() => void handleSend()}
        onStop={handleStopGeneration}
        onAttachClick={() => fileInputRef.current?.click()}
        onFileSelected={(file) => void handleFileSelected(file)}
        isLoading={isLoading}
        isUploadingDoc={isUploadingDoc}
        enterToSend={enterToSend}
        inputRef={inputRef}
        fileInputRef={fileInputRef}
      />
    </section>
  );
};

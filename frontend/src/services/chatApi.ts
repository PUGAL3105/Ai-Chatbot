import type {
  ActionConfirmResponse,
  AgentStepEvent,
  BookingData,
  ChatMemorySettings,
  ChatResponse,
  ChatStatusResponse,
  ConversationDetail,
  ConversationSummary,
  DocumentItem,
  FrontendActionPayload,
  MemorySettingsResponse,
  NavigationAction,
  PendingAction,
  SourceReference,
  SystemPromptConfig,
  TokenResponse,
  UserMemoryPolicy,
  UserProfile,
} from "../types/chat";

export interface StreamMetaPayload {
  conversation_id: string;
  sources: SourceReference[];
}

export interface StreamDonePayload {
  message_id: string;
  suggested_navigation?: NavigationAction | null;
  pending_action?: PendingAction | null;
  booking_data?: BookingData | null;
  frontend_action?: FrontendActionPayload | null;
}

export interface StreamErrorPayload {
  error_code: string;
  detail: string;
}

export interface StreamCallbacks {
  onMeta?: (payload: StreamMetaPayload) => void;
  onDelta?: (delta: string) => void;
  onDone?: (payload: StreamDonePayload) => void;
  onError?: (payload: StreamErrorPayload) => void;
  onAgentEvent?: (eventName: string, payload: AgentStepEvent) => void;
}

const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, "") ||
  "";

export class ApiError extends Error {
  status: number;
  errorCode?: string;
  requestId?: string;

  constructor(message: string, status: number, errorCode?: string, requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.requestId = requestId;
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
    });
  } catch {
    throw new ApiError(
      "Unable to reach the assistant service. Please check your connection.",
      0,
      "network_error"
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      data && typeof data.detail === "string"
        ? data.detail
        : "The assistant service returned an error.";
    throw new ApiError(detail, response.status, data?.error_code, data?.request_id);
  }

  return data as T;
}

export const chatApi = {
  getStatus(): Promise<ChatStatusResponse> {
    return requestJson<ChatStatusResponse>("/api/v1/chat/status");
  },

  login(email: string, password: string): Promise<TokenResponse> {
    return requestJson<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  getMe(token: string): Promise<UserProfile> {
    return requestJson<UserProfile>("/api/v1/auth/me", {}, token);
  },

  sendMessage(
    token: string,
    message: string,
    conversationId: string | null,
    signal?: AbortSignal
  ): Promise<ChatResponse> {
    return requestJson<ChatResponse>(
      "/api/v1/chat/messages",
      {
        method: "POST",
        signal,
        body: JSON.stringify({
          conversation_id: conversationId,
          message,
        }),
      },
      token
    );
  },

  async sendMessageStream(
    token: string,
    message: string,
    conversationId: string | null,
    callbacks: StreamCallbacks,
    signal?: AbortSignal
  ): Promise<void> {
    let response: Response;
    try {
      response = await fetch(`${API_BASE}/api/v1/chat/messages/stream`, {
        method: "POST",
        signal,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          conversation_id: conversationId,
          message,
        }),
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        throw err;
      }
      throw new ApiError(
        "Unable to reach the assistant service. Please check your connection.",
        0,
        "network_error"
      );
    }

    if (!response.ok) {
      const data = await response.json().catch(() => null);
      const detail =
        data && typeof data.detail === "string"
          ? data.detail
          : "The assistant service returned an error.";
      throw new ApiError(detail, response.status, data?.error_code, data?.request_id);
    }

    if (!response.body) {
      throw new ApiError("Streaming response body is unavailable.", 502, "stream_unavailable");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const dispatchFrame = (rawFrame: string) => {
      const lines = rawFrame.split(/\r?\n/);
      let eventName = "message";
      const dataLines: string[] = [];

      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }

      if (dataLines.length === 0) return;
      const jsonText = dataLines.join("\n");
      let parsed: unknown;
      try {
        parsed = JSON.parse(jsonText);
      } catch {
        callbacks.onError?.({
          error_code: "malformed_sse_event",
          detail: "Received an unreadable response chunk from the server.",
        });
        return;
      }

      if (eventName === "meta" && parsed && typeof parsed === "object") {
        callbacks.onMeta?.(parsed as StreamMetaPayload);
      } else if (eventName === "delta" && parsed && typeof parsed === "object") {
        const delta = (parsed as { delta?: unknown }).delta;
        if (typeof delta === "string" && delta) {
          callbacks.onDelta?.(delta);
        }
      } else if (eventName === "done" && parsed && typeof parsed === "object") {
        callbacks.onDone?.(parsed as StreamDonePayload);
      } else if (eventName === "error" && parsed && typeof parsed === "object") {
        callbacks.onError?.(parsed as StreamErrorPayload);
      } else if (
        (eventName.startsWith("agent.") ||
          eventName.startsWith("tool.") ||
          eventName.startsWith("task.") ||
          eventName === "confirmation.required") &&
        parsed &&
        typeof parsed === "object"
      ) {
        callbacks.onAgentEvent?.(eventName, parsed as AgentStepEvent);
      }
    };

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let sepIdx = buffer.indexOf("\n\n");
        while (sepIdx !== -1) {
          const frame = buffer.slice(0, sepIdx);
          buffer = buffer.slice(sepIdx + 2);
          if (frame.trim()) {
            dispatchFrame(frame);
          }
          sepIdx = buffer.indexOf("\n\n");
        }
      }
      const trailing = buffer + decoder.decode();
      if (trailing.trim()) {
        dispatchFrame(trailing);
      }
    } finally {
      reader.releaseLock();
    }
  },

  renameConversation(
    token: string,
    conversationId: string,
    title: string
  ): Promise<ConversationSummary> {
    return requestJson<ConversationSummary>(
      `/api/v1/chat/conversations/${encodeURIComponent(conversationId)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ title }),
      },
      token
    );
  },

  listConversations(token: string): Promise<ConversationSummary[]> {
    return requestJson<ConversationSummary[]>("/api/v1/chat/conversations", {}, token);
  },

  getConversation(token: string, conversationId: string): Promise<ConversationDetail> {
    return requestJson<ConversationDetail>(
      `/api/v1/chat/conversations/${encodeURIComponent(conversationId)}`,
      {},
      token
    );
  },

  deleteConversation(token: string, conversationId: string): Promise<void> {
    return requestJson<void>(
      `/api/v1/chat/conversations/${encodeURIComponent(conversationId)}`,
      { method: "DELETE" },
      token
    );
  },

  submitFeedback(
    token: string,
    messageId: string,
    feedback: "helpful" | "not_helpful",
    comment?: string
  ): Promise<{ success: boolean; message_id: string; feedback: string }> {
    return requestJson(
      "/api/v1/chat/feedback",
      {
        method: "POST",
        body: JSON.stringify({ message_id: messageId, feedback, comment }),
      },
      token
    );
  },

  confirmAction(
    token: string,
    actionId: string,
    confirm: boolean
  ): Promise<ActionConfirmResponse> {
    return requestJson<ActionConfirmResponse>(
      `/api/v1/chat/actions/${encodeURIComponent(actionId)}/confirm`,
      {
        method: "POST",
        body: JSON.stringify({ confirm }),
      },
      token
    );
  },

  listDocuments(token: string, includeObsolete = false): Promise<DocumentItem[]> {
    const query = includeObsolete ? "?include_obsolete=true" : "";
    return requestJson<DocumentItem[]>(`/api/v1/documents${query}`, {}, token);
  },

  getDocumentVersions(token: string, documentId: string): Promise<DocumentItem[]> {
    return requestJson<DocumentItem[]>(
      `/api/v1/documents/${encodeURIComponent(documentId)}/versions`,
      {},
      token
    );
  },

  deactivateDocument(
    token: string,
    documentId: string
  ): Promise<{ success: boolean; document_id: string; status: string }> {
    return requestJson(
      `/api/v1/documents/${encodeURIComponent(documentId)}`,
      { method: "DELETE" },
      token
    );
  },

  ingestDocument(
    token: string,
    file: File,
    title: string,
    accessScope: string
  ): Promise<{ success: boolean; document: DocumentItem; chunks_created: number }> {
    const form = new FormData();
    form.append("file", file);
    form.append("title", title);
    form.append("access_scope", accessScope);
    return requestJson(
      "/api/v1/documents/ingest",
      {
        method: "POST",
        body: form,
      },
      token
    );
  },

  getAgentPrompt(token: string): Promise<SystemPromptConfig> {
    return requestJson<SystemPromptConfig>("/api/v1/agent/prompt", {}, token);
  },

  updateAgentPrompt(
    token: string,
    payload: Omit<SystemPromptConfig, "id" | "version" | "model">
  ): Promise<SystemPromptConfig> {
    return requestJson<SystemPromptConfig>(
      "/api/v1/agent/prompt",
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
      token
    );
  },

  getMemorySettings(token: string): Promise<MemorySettingsResponse> {
    return requestJson<MemorySettingsResponse>("/api/v1/agent/memory-settings", {}, token);
  },

  updateMemorySettings(
    token: string,
    payload: Omit<ChatMemorySettings, "version" | "updated_at" | "restart_required_settings">
  ): Promise<MemorySettingsResponse> {
    return requestJson<MemorySettingsResponse>(
      "/api/v1/agent/memory-settings",
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
      token
    );
  },

  getMemoryPolicy(token: string): Promise<UserMemoryPolicy> {
    return requestJson<UserMemoryPolicy>("/api/v1/agent/memory-policy", {}, token);
  },
};

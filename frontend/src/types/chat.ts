export type AppView = "chat_home" | "chat_history" | "settings" | "about";

export type RouteKey =
  | "dashboard"
  | "my_requests"
  | "reports"
  | "help_center"
  | "settings";

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  status: string;
  roles: string[];
  permissions: string[];
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserProfile;
}

export interface SourceReference {
  document_id: string;
  document_title: string;
  page: number;
  section?: string | null;
  chunk_id: string;
  score: number;
}

export interface NavigationAction {
  route_key: string;
  label: string;
}

export interface PendingAction {
  action_id: string;
  action_type: string;
  title: string;
  summary: string;
  payload: Record<string, unknown>;
  status: "pending" | "executed" | "cancelled" | "failed";
}

export interface AgentStepEvent {
  event: string;
  detail: string;
  ts?: number;
}

export interface BookingData {
  booking_id?: string;
  booking_code: string;
  service_type: string;
  location: string;
  status: "pending" | "in_progress" | "completed" | "cancelled" | "failed";
  eta_minutes?: number | null;
  eta_text?: string | null;
  vehicle?: string | null;
  driver?: {
    name: string;
    phone: string;
    vehicle_number: string;
    rating?: number;
  } | null;
}

export interface SystemPromptConfig {
  id?: string | null;
  version: number;
  name: string;
  identity: string;
  personality: string;
  capabilities: string[];
  execution_policy: string;
  security_policy: string;
  response_format: string;
  max_iterations: number;
  model?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: string;
  clientStatus?: "sending" | "sent" | "error";
  feedback?: "helpful" | "not_helpful" | null;
  sources: SourceReference[];
  suggested_navigation?: NavigationAction | null;
  pending_action?: PendingAction | null;
  bookingData?: BookingData | null;
  agentSteps?: AgentStepEvent[];
  created_at: string;
  actionResultMessage?: string | null;
}

export interface ChatResponse {
  success: boolean;
  conversation_id: string;
  message_id: string;
  answer: string;
  sources: SourceReference[];
  suggested_navigation?: NavigationAction | null;
  pending_action?: PendingAction | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  last_message_preview?: string | null;
  last_message_at?: string | null;
}

export interface ConversationDetail {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: ChatMessage[];
}

export type FrontendActionType =
  | "OPEN_CHAT_HISTORY"
  | "OPEN_BOOKINGS"
  | "OPEN_VEHICLES"
  | "OPEN_PAYMENT_HISTORY"
  | "OPEN_PROFILE"
  | "OPEN_SETTINGS"
  | "OPEN_ABOUT";

export interface FrontendActionPayload {
  action: FrontendActionType;
  reason?: string | null;
}

export interface ActionConfirmResponse {
  success: boolean;
  action_id: string;
  status: "pending" | "executed" | "cancelled" | "failed";
  message: string;
  result?: Record<string, unknown> | null;
}

export interface ChatStatusResponse {
  status: "online" | "degraded" | "offline";
  provider_configured: boolean;
  rag_enabled: boolean;
  allowed_routes: NavigationAction[];
}

export interface DocumentItem {
  id: string;
  title: string;
  filename: string;
  content_type: string;
  version: number;
  access_scope: string[];
  status: string;
  checksum: string;
  chunk_count: number;
  uploaded_by?: string | null;
  uploaded_by_email?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ChatMemorySettings {
  version: number;
  redis_memory_enabled: boolean;
  redis_inactivity_timeout_minutes: number;
  max_cached_messages: number;
  summary_ttl_minutes: number;
  task_state_ttl_minutes: number;
  pending_action_ttl_minutes: number;
  pg_permanent_history_enabled: boolean;
  pg_auto_persistence_enabled: boolean;
  pg_restoration_enabled: boolean;
  pg_retention_days: number | null;
  restore_previous_conversation: boolean;
  show_previous_conversations: boolean;
  max_conversations_displayed: number;
  allow_new_conversation: boolean;
  updated_at?: string | null;
  restart_required_settings?: string[];
}

export interface MemoryMonitoringStats {
  redis_status: "ok" | "degraded" | "disabled";
  active_cached_conversations: number;
  persisted_conversations: number;
  cache_expiration_events: number;
  pg_restoration_events: number;
  last_successful_persistence_at: string | null;
}

export interface MemorySettingsResponse {
  settings: ChatMemorySettings;
  monitoring: MemoryMonitoringStats;
}

export interface UserMemoryPolicy {
  restore_previous_conversation: boolean;
  show_previous_conversations: boolean;
  max_conversations_displayed: number;
  allow_new_conversation: boolean;
  redis_memory_enabled: boolean;
  pg_restoration_enabled: boolean;
}

export interface UsageMetadata {
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
}

export interface ModelInfo {
  id: string;
  provider: string;
  model_name: string;
  display_name: string;
  available: boolean;
  supports_streaming: boolean;
  is_default: boolean;
}

export interface ModelsResponse {
  models: ModelInfo[];
}

export interface HealthResponse {
  status: "ok" | "degraded";
  database: { status: "ok" | "unavailable" };
  redis: { status: "ok" | "unavailable" };
  llm: {
    default_provider: string;
    default_model: string;
    failover_enabled: boolean;
    providers: Record<string, { configured: boolean }>;
  };
}

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  conversations: ConversationSummary[];
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string | null;
  model?: string | null;
  usage_metadata?: UsageMetadata | null;
  finish_reason?: string | null;
  created_at: string;
  failover_used?: boolean;
  failover_reason?: string | null;
  isStreaming?: boolean;
}

export interface ConversationDetailResponse {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: ChatMessage[];
}

export interface ActivityStep {
  step: string;
  label: string;
  status: "pending" | "in_progress" | "completed" | "error";
  detail?: string;
}

export interface StreamStartedPayload {
  conversation_id: string;
  user_message_id: string;
  message_id: string;
  requested_model: string;
  provider: string;
  model: string;
  failover_used: boolean;
  failover_reason?: string | null;
}

export interface StreamCompletedPayload {
  conversation_id: string;
  message_id: string;
  role: "assistant";
  status: "completed";
  provider: string;
  model: string;
  finish_reason?: string | null;
  usage_metadata?: UsageMetadata | null;
  failover_used: boolean;
  failover_reason?: string | null;
}

export interface StreamErrorPayload {
  code: string;
  message: string;
  retryable: boolean;
  provider?: string | null;
}

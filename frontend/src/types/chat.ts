export interface UsageMetadata {
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  database: { status: "ok" | "unavailable" };
  redis: { status: "ok" | "unavailable" };
  llm: {
    provider: "google";
    model: string;
    configured: boolean;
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

export interface Citation {
  id: string;
  file_name: string;
  page: number | null;
  heading: string | null;
  chunk_index: number;
  excerpt: string;
}

export interface ChatMessage {
  citations?: Citation[] | null;
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string | null;
  model?: string | null;
  usage_metadata?: UsageMetadata | null;
  finish_reason?: string | null;
  created_at: string;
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
  provider: string;
  model: string;
}

export interface StreamCompletedPayload {
  citations?: Citation[];
  conversation_id: string;
  message_id: string;
  role: "assistant";
  status: "completed";
  provider: string;
  model: string;
  finish_reason?: string | null;
  usage_metadata?: UsageMetadata | null;
}

export interface StreamErrorPayload {
  code: string;
  message: string;
  retryable: boolean;
  provider?: string | null;
}

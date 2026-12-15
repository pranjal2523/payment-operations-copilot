import type {
  ConversationDetailResponse,
  ConversationListResponse,
  HealthResponse,
  ModelsResponse,
} from "@/types/chat";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });

  if (!response.ok) {
    let errorMessage = `Request failed with status ${response.status}`;
    try {
      const body = await response.json();
      if (body?.error?.message) {
        errorMessage = body.error.message;
      }
    } catch {
      // Ignore JSON parsing failure on non-JSON errors
    }
    throw new Error(errorMessage);
  }

  return response.json() as Promise<T>;
}

export const apiClient = {
  getHealth: () => requestJson<HealthResponse>("/api/v1/health"),
  getModels: (refresh = false) =>
    requestJson<ModelsResponse>(refresh ? "/api/v1/models?refresh=true" : "/api/v1/models"),
  getConversations: () => requestJson<ConversationListResponse>("/api/v1/conversations"),
  getConversation: (conversationId: string) =>
    requestJson<ConversationDetailResponse>(`/api/v1/conversations/${conversationId}`),
};

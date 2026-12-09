import { API_BASE_URL } from "@/services/apiClient";
import type {
  ActivityStep,
  StreamCompletedPayload,
  StreamErrorPayload,
  StreamStartedPayload,
  UsageMetadata,
} from "@/types/chat";

export type ChatSSEEvent =
  | { event: "activity"; data: ActivityStep }
  | { event: "stream_started"; data: StreamStartedPayload }
  | { event: "delta"; data: { text: string } }
  | { event: "usage"; data: UsageMetadata }
  | { event: "completed"; data: StreamCompletedPayload }
  | { event: "error"; data: StreamErrorPayload };

export function parseSSEFrame(rawBlock: string): ChatSSEEvent | null {
  const trimmed = rawBlock.trim();
  if (!trimmed) return null;

  let eventName = "";
  const dataLines: string[] = [];

  for (const line of trimmed.split("\n")) {
    if (line.startsWith("event:")) {
      eventName = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trim());
    }
  }

  if (!eventName || dataLines.length === 0) {
    return null;
  }

  const parsedData = JSON.parse(dataLines.join("\n"));
  return {
    event: eventName,
    data: parsedData,
  } as ChatSSEEvent;
}

export interface StreamChatOptions {
  conversationId: string | null;
  message: string;
  model: string | null;
  signal: AbortSignal;
  onEvent: (event: ChatSSEEvent) => void;
}

export async function streamChatRequest({
  conversationId,
  message,
  model,
  signal,
  onEvent,
}: StreamChatOptions): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({
      conversation_id: conversationId,
      message,
      model,
    }),
    signal,
  });

  if (!response.ok) {
    let errorMessage = `Unable to start stream (HTTP ${response.status})`;
    try {
      const payload = await response.json();
      if (payload?.error?.message) {
        errorMessage = payload.error.message;
      }
    } catch {
      // Non-JSON error body
    }
    throw new Error(errorMessage);
  }

  if (!response.body) {
    throw new Error("Streaming response body is empty.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }

      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let delimiterIdx = buffer.indexOf("\n\n");
      while (delimiterIdx !== -1) {
        const rawBlock = buffer.slice(0, delimiterIdx);
        buffer = buffer.slice(delimiterIdx + 2);
        const parsed = parseSSEFrame(rawBlock);
        if (parsed) {
          onEvent(parsed);
        }
        delimiterIdx = buffer.indexOf("\n\n");
      }
    }

    buffer += decoder.decode().replace(/\r\n/g, "\n");
    if (buffer.trim()) {
      const parsed = parseSSEFrame(buffer);
      if (parsed) {
        onEvent(parsed);
      }
    }
  } finally {
    reader.releaseLock();
  }
}

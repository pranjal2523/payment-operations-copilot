import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { streamChatRequest } from "@/services/chatStream";
import type { ActivityStep, ChatMessage } from "@/types/chat";

interface UseChatStreamParams {
  conversationId: string | null;
  selectedModel: string | null;
  onConversationCreated: (newConversationId: string) => void;
}

export function useChatStream({
  conversationId,
  selectedModel,
  onConversationCreated,
}: UseChatStreamParams) {
  const queryClient = useQueryClient();
  const abortControllerRef = useRef<AbortController | null>(null);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [activities, setActivities] = useState<ActivityStep[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [isThinking, setIsThinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [failoverNotice, setFailoverNotice] = useState<string | null>(null);
  const [activeModel, setActiveModel] = useState<string | null>(null);

  // Sync loaded server messages when switching conversations (outside active stream)
  const syncServerMessages = useCallback(
    (serverMessages: ChatMessage[]) => {
      if (!isStreaming) {
        setMessages(serverMessages);
      }
    },
    [isStreaming],
  );

  const resetTurnUI = useCallback(() => {
    setActivities([]);
    setError(null);
    setFailoverNotice(null);
    setActiveModel(null);
  }, []);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const stopStreaming = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setIsStreaming(false);
    setIsThinking(false);
    setMessages((prev) =>
      prev.map((msg) => (msg.isStreaming ? { ...msg, isStreaming: false } : msg)),
    );
  }, []);

  const sendMessage = useCallback(
    async (rawText: string, overrideConversationId?: string | null) => {
      const trimmed = rawText.trim();
      if (!trimmed || isStreaming) return;

      const targetConversationId =
        overrideConversationId !== undefined ? overrideConversationId : conversationId;

      resetTurnUI();
      setIsStreaming(true);
      setIsThinking(true);
      setActiveModel(selectedModel);

      const nowIso = new Date().toISOString();
      const tempUserId = `temp-user-${Date.now()}`;
      const tempAssistantId = `temp-assistant-${Date.now()}`;

      const optimisticUser: ChatMessage = {
        id: tempUserId,
        conversation_id: targetConversationId || "pending",
        role: "user",
        content: trimmed,
        created_at: nowIso,
      };

      const optimisticAssistant: ChatMessage = {
        id: tempAssistantId,
        conversation_id: targetConversationId || "pending",
        role: "assistant",
        content: "",
        model: selectedModel,
        created_at: nowIso,
        isStreaming: true,
      };

      setMessages((prev) => [...prev, optimisticUser, optimisticAssistant]);

      const controller = new AbortController();
      abortControllerRef.current = controller;

      let resolvedConversationId = targetConversationId;

      try {
        await streamChatRequest({
          conversationId: targetConversationId,
          message: trimmed,
          model: selectedModel,
          signal: controller.signal,
          onEvent: (evt) => {
            if (evt.event === "activity") {
              setActivities((prev) => {
                const idx = prev.findIndex((item) => item.step === evt.data.step);
                if (idx === -1) return [...prev, evt.data];
                const next = [...prev];
                next[idx] = evt.data;
                return next;
              });
              return;
            }

            if (evt.event === "stream_started") {
              resolvedConversationId = evt.data.conversation_id;
              setActiveModel(evt.data.model);
              if (evt.data.failover_used && evt.data.failover_reason) {
                setFailoverNotice(evt.data.failover_reason);
              }
              setMessages((prev) =>
                prev.map((msg) => {
                  if (msg.id === tempUserId) {
                    return {
                      ...msg,
                      id: evt.data.user_message_id,
                      conversation_id: evt.data.conversation_id,
                    };
                  }
                  if (msg.id === tempAssistantId) {
                    return {
                      ...msg,
                      conversation_id: evt.data.conversation_id,
                      provider: evt.data.provider,
                      model: evt.data.model,
                      failover_used: evt.data.failover_used,
                      failover_reason: evt.data.failover_reason,
                    };
                  }
                  return msg;
                }),
              );
              if (!targetConversationId) {
                onConversationCreated(evt.data.conversation_id);
              }
              return;
            }

            if (evt.event === "delta") {
              setIsThinking(false);
              setMessages((prev) =>
                prev.map((msg) =>
                  msg.id === tempAssistantId
                    ? { ...msg, content: msg.content + evt.data.text }
                    : msg,
                ),
              );
              return;
            }

            if (evt.event === "usage") {
              setMessages((prev) =>
                prev.map((msg) =>
                  msg.id === tempAssistantId
                    ? { ...msg, usage_metadata: evt.data }
                    : msg,
                ),
              );
              return;
            }

            if (evt.event === "error") {
              setIsThinking(false);
              setError(evt.data.message);
              setMessages((prev) =>
                prev.map((msg) =>
                  msg.id === tempAssistantId ? { ...msg, isStreaming: false } : msg,
                ),
              );
              return;
            }

            if (evt.event === "completed") {
              setIsThinking(false);
              setMessages((prev) =>
                prev.map((msg) =>
                  msg.id === tempAssistantId
                    ? {
                        ...msg,
                        id: evt.data.message_id,
                        conversation_id: evt.data.conversation_id,
                        provider: evt.data.provider,
                        model: evt.data.model,
                        finish_reason: evt.data.finish_reason,
                        usage_metadata: evt.data.usage_metadata ?? msg.usage_metadata,
                        failover_used: evt.data.failover_used,
                        failover_reason: evt.data.failover_reason,
                        isStreaming: false,
                      }
                    : msg,
                ),
              );
              void queryClient.invalidateQueries({ queryKey: ["conversations"] });
              void queryClient.invalidateQueries({
                queryKey: ["conversation", evt.data.conversation_id],
              });
            }
          },
        });
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          return;
        }
        const message =
          err instanceof Error ? err.message : "Failed to stream response.";
        setError(message);
        setIsThinking(false);
        setMessages((prev) =>
          prev.filter((msg) => !(msg.id === tempAssistantId && !msg.content)),
        );
        if (resolvedConversationId) {
          void queryClient.invalidateQueries({ queryKey: ["conversations"] });
        }
      } finally {
        setIsStreaming(false);
        setIsThinking(false);
        abortControllerRef.current = null;
      }
    },
    [
      conversationId,
      isStreaming,
      onConversationCreated,
      queryClient,
      resetTurnUI,
      selectedModel,
    ],
  );

  const retryLastPrompt = useCallback(() => {
    if (isStreaming) return;
    const lastUserMessage = [...messages].reverse().find((m) => m.role === "user");
    if (!lastUserMessage) return;
    void sendMessage(lastUserMessage.content);
  }, [isStreaming, messages, sendMessage]);

  return {
    messages,
    setMessages,
    syncServerMessages,
    activities,
    isStreaming,
    isThinking,
    error,
    failoverNotice,
    activeModel,
    sendMessage,
    stopStreaming,
    retryLastPrompt,
    resetTurnUI,
  };
}

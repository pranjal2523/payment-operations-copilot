import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, Menu, RotateCcw } from "lucide-react";
import { ActivityTimeline } from "@/components/chat/ActivityTimeline";
import { ChatInput } from "@/components/chat/ChatInput";
import { ChatMessageItem } from "@/components/chat/ChatMessageItem";
import { WelcomeScreen } from "@/components/chat/WelcomeScreen";
import { Sidebar } from "@/components/layout/Sidebar";
import { Button } from "@/components/ui/button";
import { useChatStream } from "@/hooks/useChatStream";
import { apiClient } from "@/services/apiClient";

export function ChatPage() {
  const { conversationId = null } = useParams<{ conversationId?: string }>();
  const navigate = useNavigate();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [selectedModel, setSelectedModel] = useState<string | null>(null);

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const shouldAutoScrollRef = useRef(true);

  const modelsQuery = useQuery({
    queryKey: ["models"],
    queryFn: () => apiClient.getModels(false),
    staleTime: 60_000,
  });

  const [isRefreshingModels, setIsRefreshingModels] = useState(false);

  const handleRefreshModels = async () => {
    setIsRefreshingModels(true);
    try {
      await apiClient.getModels(true);
      await modelsQuery.refetch();
    } finally {
      setIsRefreshingModels(false);
    }
  };

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: apiClient.getConversations,
  });

  const conversationDetailQuery = useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => apiClient.getConversation(conversationId!),
    enabled: Boolean(conversationId),
  });

  const models = modelsQuery.data?.models ?? [];

  useEffect(() => {
    if (!selectedModel && models.length > 0) {
      const preferred =
        models.find((m) => m.is_default && m.available) ??
        models.find(
          (m) =>
            m.available &&
            (m.provider.toLowerCase() === "qwen" || m.id.toLowerCase().includes("qwen")),
        ) ??
        models.find((m) => m.is_default) ??
        models.find((m) => m.available) ??
        models[0];
      if (preferred) {
        setSelectedModel(preferred.id);
      }
    }
  }, [models, selectedModel]);

  const {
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
  } = useChatStream({
    conversationId,
    selectedModel,
    onConversationCreated: (newId) => {
      navigate(`/chat/${newId}`, { replace: true });
    },
  });

  useEffect(() => {
    if (!conversationId) {
      if (!isStreaming) {
        setMessages([]);
        resetTurnUI();
      }
      return;
    }
    if (conversationDetailQuery.data?.messages) {
      syncServerMessages(conversationDetailQuery.data.messages);
    }
  }, [
    conversationId,
    conversationDetailQuery.data,
    isStreaming,
    resetTurnUI,
    setMessages,
    syncServerMessages,
  ]);

  const handleScroll = () => {
    const el = scrollContainerRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    shouldAutoScrollRef.current = distanceFromBottom < 96;
  };

  useEffect(() => {
    const el = scrollContainerRef.current;
    if (!el || !shouldAutoScrollRef.current) return;
    el.scrollTop = el.scrollHeight;
  }, [messages, activities, isThinking]);

  const handleNewChat = () => {
    if (isStreaming) {
      stopStreaming();
    }
    setMessages([]);
    resetTurnUI();
    setMobileMenuOpen(false);
    navigate("/");
  };

  const handleSelectConversation = (id: string) => {
    if (isStreaming) {
      stopStreaming();
    }
    resetTurnUI();
    setMobileMenuOpen(false);
    navigate(`/chat/${id}`);
  };

  const displayedModelInfo = useMemo(() => {
    const targetId = activeModel || selectedModel;
    return models.find((m) => m.id === targetId) ?? null;
  }, [activeModel, models, selectedModel]);

  const lastAssistantIndex = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === "assistant") return i;
    }
    return -1;
  }, [messages]);

  return (
    <div className="flex h-screen w-full overflow-hidden bg-background">
      {/* Desktop Sidebar */}
      <div className="hidden md:flex">
        <Sidebar
          conversations={conversationsQuery.data?.conversations ?? []}
          activeConversationId={conversationId}
          collapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed((prev) => !prev)}
          onNewChat={handleNewChat}
          onSelectConversation={handleSelectConversation}
        />
      </div>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div
            className="fixed inset-0 bg-slate-950/30"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="relative z-50 h-full">
            <Sidebar
              conversations={conversationsQuery.data?.conversations ?? []}
              activeConversationId={conversationId}
              collapsed={false}
              onToggleCollapse={() => setMobileMenuOpen(false)}
              onNewChat={handleNewChat}
              onSelectConversation={handleSelectConversation}
            />
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-border bg-card/80 px-4 backdrop-blur">
          <div className="flex items-center gap-2.5">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="md:hidden"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open sidebar"
            >
              <Menu className="h-4 w-4" />
            </Button>
            <h2 className="truncate text-sm font-medium text-foreground">
              {conversationDetailQuery.data?.title ?? "New Conversation"}
            </h2>
          </div>

          {displayedModelInfo && (
            <div className="flex items-center gap-2 text-xs">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-background px-2.5 py-1 font-medium text-foreground">
                <span
                  className={
                    isStreaming
                      ? "h-2 w-2 animate-pulse rounded-full bg-emerald-500"
                      : "h-2 w-2 rounded-full bg-slate-400"
                  }
                />
                {displayedModelInfo.display_name}
              </span>
            </div>
          )}
        </header>

        <main
          ref={scrollContainerRef}
          onScroll={handleScroll}
          className="flex flex-1 flex-col overflow-y-auto px-4"
        >
          {messages.length === 0 && !conversationId ? (
            <WelcomeScreen onSelectPrompt={(prompt) => void sendMessage(prompt, null)} />
          ) : (
            <div className="mx-auto w-full max-w-3xl flex-1 py-6">
              {conversationDetailQuery.isLoading && messages.length === 0 ? (
                <p className="py-8 text-center text-sm text-muted-foreground">
                  Loading conversation...
                </p>
              ) : (
                <>
                  {messages.map((msg, idx) => (
                    <ChatMessageItem
                      key={msg.id}
                      message={msg}
                      isThinking={isThinking && msg.isStreaming}
                      canRetry={!isStreaming && idx === lastAssistantIndex}
                      onRetry={retryLastPrompt}
                    />
                  ))}

                  {activities.length > 0 && (
                    <ActivityTimeline steps={activities} isStreaming={isStreaming} />
                  )}

                  {failoverNotice && (
                    <div className="mb-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                      <span>{failoverNotice}</span>
                    </div>
                  )}

                  {error && (
                    <div
                      role="alert"
                      className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-900"
                    >
                      <div className="flex items-start gap-2">
                        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
                        <span>{error}</span>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={retryLastPrompt}
                        className="shrink-0 border-red-200 bg-white text-red-700 hover:bg-red-100"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        <span>Retry</span>
                      </Button>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </main>

        <ChatInput
          models={models}
          selectedModel={selectedModel}
          onSelectModel={setSelectedModel}
          onRefreshModels={() => void handleRefreshModels()}
          isRefreshingModels={isRefreshingModels}
          isStreaming={isStreaming}
          onSend={(msg) => void sendMessage(msg)}
          onStop={stopStreaming}
        />
      </div>
    </div>
  );
}

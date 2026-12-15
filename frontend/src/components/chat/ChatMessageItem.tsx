import { useState } from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  Bot,
  Check,
  Copy,
  RotateCcw,
  User,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { ChatMessage } from "@/types/chat";

interface ChatMessageItemProps {
  message: ChatMessage;
  isThinking?: boolean;
  canRetry?: boolean;
  onRetry?: () => void;
}

const PROVIDER_LABELS: Record<string, string> = {
  qwen: "Qwen",
  anthropic: "Anthropic",
  amazon: "Amazon",
  meta: "Meta",
  mistral: "Mistral",
  cohere: "Cohere",
  deepseek: "DeepSeek",
  ai21: "AI21",
  openai: "OpenAI",
  bedrock: "AWS Bedrock",
};

export function ChatMessageItem({
  message,
  isThinking = false,
  canRetry = false,
  onRetry,
}: ChatMessageItemProps) {
  const [copied, setCopied] = useState(false);
  const isUser = message.role === "user";

  const handleCopy = async () => {
    if (!message.content) return;
    await navigator.clipboard.writeText(message.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const providerLabel = message.provider
    ? PROVIDER_LABELS[message.provider] ?? message.provider
    : null;

  return (
    <div
      className={cn(
        "group flex w-full gap-3.5 py-4",
        isUser ? "justify-end" : "justify-start",
      )}
    >
      {!isUser && (
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border bg-card shadow-sm">
          <Bot className="h-4 w-4 text-slate-700" />
        </div>
      )}

      <div
        className={cn(
          "flex flex-col gap-1.5",
          isUser ? "max-w-[80%] items-end" : "min-w-0 flex-1 items-start",
        )}
      >
        {isUser ? (
          <div className="rounded-2xl rounded-tr-sm bg-primary px-4 py-2.5 text-sm leading-relaxed text-primary-foreground shadow-sm">
            <p className="whitespace-pre-wrap break-words">{message.content}</p>
          </div>
        ) : (
          <div className="w-full rounded-2xl border border-border bg-card px-4 py-3.5 shadow-sm">
            {message.failover_used && message.failover_reason && (
              <div className="mb-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50/80 px-3 py-2 text-xs text-amber-900">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                <span>{message.failover_reason}</span>
              </div>
            )}

            {isThinking && !message.content ? (
              <div
                className="flex items-center gap-2 py-1 text-sm text-muted-foreground"
                aria-live="polite"
              >
                <span className="inline-flex gap-1">
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-400 [animation-delay:-0.3s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-400 [animation-delay:-0.15s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-400" />
                </span>
                <span>Thinking...</span>
              </div>
            ) : (
              <div className="markdown-body">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  rehypePlugins={[rehypeHighlight]}
                >
                  {message.content}
                </ReactMarkdown>
              </div>
            )}

            {!message.isStreaming && message.content && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5">
                <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
                  {(providerLabel || message.model) && (
                    <span className="rounded-md bg-muted px-2 py-0.5 font-medium text-foreground/80">
                      {providerLabel ? `${providerLabel}` : ""}
                      {providerLabel && message.model ? " · " : ""}
                      {message.model}
                    </span>
                  )}
                  {message.usage_metadata?.total_tokens != null && (
                    <span>{message.usage_metadata.total_tokens} tokens</span>
                  )}
                </div>

                <div className="flex items-center gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={handleCopy}
                    className="h-7 px-2 text-xs"
                    aria-label="Copy response"
                  >
                    {copied ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                        <span>Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" />
                        <span>Copy</span>
                      </>
                    )}
                  </Button>
                  {canRetry && onRetry && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={onRetry}
                      className="h-7 px-2 text-xs"
                      aria-label="Retry response"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      <span>Retry</span>
                    </Button>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {isUser && (
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border bg-muted">
          <User className="h-4 w-4 text-slate-700" />
        </div>
      )}
    </div>
  );
}

import { useRef, useState } from "react";
import { ArrowUp, Loader2, Sparkles, Square } from "lucide-react";
import { Button } from "@/components/ui/button";

interface ChatInputProps {
  modelLabel?: string;
  isStreaming: boolean;
  onSend: (message: string) => void;
  onStop: () => void;
}

export function ChatInput({
  modelLabel = "Gemini",
  isStreaming,
  onSend,
  onStop,
}: ChatInputProps) {
  const [value, setValue] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const canSend = Boolean(value.trim()) && !isStreaming;

  const adjustHeight = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  };

  const submit = () => {
    if (!canSend) return;
    const text = value.trim();
    setValue("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
    onSend(text);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="border-t border-border bg-background/95 px-4 py-3 backdrop-blur">
      <div className="mx-auto max-w-3xl">
        <div className="rounded-2xl border border-border bg-card p-2.5 shadow-sm focus-within:border-slate-400">
          <textarea
            ref={textareaRef}
            rows={1}
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              adjustHeight();
            }}
            onKeyDown={handleKeyDown}
            placeholder="Ask about UPI failures, gateway routing, transaction metrics..."
            aria-label="Chat message input"
            disabled={isStreaming}
            className="max-h-44 w-full resize-none bg-transparent px-2 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none disabled:opacity-70"
          />

          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2">
            <div className="flex items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 py-1 text-xs font-medium text-foreground">
                <Sparkles className="h-3.5 w-3.5 text-slate-600" />
                {modelLabel}
              </span>
              {isStreaming && (
                <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Streaming...
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <span className="hidden text-[11px] text-muted-foreground sm:inline">
                Enter to send · Shift+Enter for new line
              </span>
              {isStreaming ? (
                <Button
                  type="button"
                  size="sm"
                  variant="destructive"
                  onClick={onStop}
                  aria-label="Stop generating"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                  <span>Stop</span>
                </Button>
              ) : (
                <Button
                  type="button"
                  size="sm"
                  disabled={!canSend}
                  onClick={submit}
                  aria-label="Send message"
                >
                  <ArrowUp className="h-4 w-4" />
                  <span>Send</span>
                </Button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

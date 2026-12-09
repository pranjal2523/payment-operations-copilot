import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Loader2,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { ActivityStep } from "@/types/chat";

interface ActivityTimelineProps {
  steps: ActivityStep[];
  isStreaming: boolean;
}

/**
 * Reusable execution activity component designed to display real observable
 * backend steps today and future LangGraph/agent execution traces later.
 */
export function ActivityTimeline({ steps, isStreaming }: ActivityTimelineProps) {
  const [expanded, setExpanded] = useState(true);

  if (steps.length === 0) {
    return null;
  }

  const latestStep = steps[steps.length - 1];

  return (
    <div className="mb-3 rounded-xl border border-border bg-card/80 px-3.5 py-2.5 text-xs shadow-sm">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 text-left font-medium text-foreground"
      >
        <span className="flex items-center gap-2">
          {isStreaming ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-600" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
          )}
          <span>{isStreaming ? latestStep.label : "Request activity"}</span>
        </span>
        <span className="flex items-center gap-1 text-[11px] font-normal text-muted-foreground">
          {steps.length} {steps.length === 1 ? "step" : "steps"}
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" />
          )}
        </span>
      </button>

      {expanded && (
        <ol className="mt-2.5 space-y-1.5 border-t border-border/70 pt-2">
          {steps.map((item) => (
            <li
              key={item.step}
              className={cn(
                "flex items-center gap-2 text-xs",
                item.status === "completed" && "text-muted-foreground",
                item.status === "in_progress" && "font-medium text-foreground",
                item.status === "error" && "text-red-600",
              )}
            >
              {item.status === "completed" && (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
              )}
              {item.status === "in_progress" && (
                <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-slate-700" />
              )}
              {item.status === "error" && (
                <AlertCircle className="h-3.5 w-3.5 shrink-0 text-red-600" />
              )}
              {item.status === "pending" && (
                <Circle className="h-3.5 w-3.5 shrink-0 text-slate-300" />
              )}
              <span>{item.label}</span>
              {item.detail && (
                <span className="text-[11px] text-muted-foreground">
                  · {item.detail}
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

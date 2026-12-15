import { Cpu, RefreshCw } from "lucide-react";
import type { ModelInfo } from "@/types/chat";

interface ModelSelectorProps {
  models: ModelInfo[];
  selectedModel: string | null;
  onSelectModel: (modelId: string) => void;
  onRefreshModels?: () => void;
  isRefreshing?: boolean;
  disabled?: boolean;
}

export function ModelSelector({
  models,
  selectedModel,
  onSelectModel,
  onRefreshModels,
  isRefreshing = false,
  disabled = false,
}: ModelSelectorProps) {
  const effectiveValue =
    selectedModel ||
    models.find((m) => m.is_default)?.id ||
    models.find((m) => m.provider === "qwen" || m.id.toLowerCase().includes("qwen"))?.id ||
    models[0]?.id ||
    "";

  return (
    <div className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs shadow-sm">
      <Cpu className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
      <label htmlFor="model-selector" className="sr-only">
        Select AWS Bedrock model
      </label>
      <select
        id="model-selector"
        value={effectiveValue}
        disabled={disabled || models.length === 0}
        onChange={(e) => onSelectModel(e.target.value)}
        className="max-w-[230px] truncate bg-transparent text-xs font-medium text-foreground focus:outline-none disabled:cursor-not-allowed disabled:opacity-60 sm:max-w-[280px]"
      >
        {models.length === 0 ? (
          <option value="">Loading Bedrock models...</option>
        ) : (
          models.map((model) => (
            <option
              key={model.id}
              value={model.id}
              disabled={!model.available}
            >
              {model.display_name}
              {!model.available ? " (AWS not configured)" : ""}
            </option>
          ))
        )}
      </select>
      {onRefreshModels && (
        <button
          type="button"
          onClick={onRefreshModels}
          disabled={disabled || isRefreshing}
          title="Refresh available Bedrock models"
          aria-label="Refresh available Bedrock models"
          className="ml-0.5 rounded p-0.5 text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:opacity-50"
        >
          <RefreshCw className={`h-3 w-3 ${isRefreshing ? "animate-spin" : ""}`} />
        </button>
      )}
    </div>
  );
}

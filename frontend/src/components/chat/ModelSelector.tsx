import { Cpu } from "lucide-react";
import type { ModelInfo } from "@/types/chat";

interface ModelSelectorProps {
  models: ModelInfo[];
  selectedModel: string | null;
  onSelectModel: (modelId: string) => void;
  disabled?: boolean;
}

export function ModelSelector({
  models,
  selectedModel,
  onSelectModel,
  disabled = false,
}: ModelSelectorProps) {
  const effectiveValue =
    selectedModel ||
    models.find((m) => m.is_default)?.id ||
    models[0]?.id ||
    "";

  return (
    <div className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs shadow-sm">
      <Cpu className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
      <label htmlFor="model-selector" className="sr-only">
        Select AI model
      </label>
      <select
        id="model-selector"
        value={effectiveValue}
        disabled={disabled || models.length === 0}
        onChange={(e) => onSelectModel(e.target.value)}
        className="bg-transparent text-xs font-medium text-foreground focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
      >
        {models.length === 0 ? (
          <option value="">Loading models...</option>
        ) : (
          models.map((model) => (
            <option
              key={model.id}
              value={model.id}
              disabled={!model.available}
            >
              {model.display_name}
              {!model.available ? " (Not configured)" : ""}
            </option>
          ))
        )}
      </select>
    </div>
  );
}

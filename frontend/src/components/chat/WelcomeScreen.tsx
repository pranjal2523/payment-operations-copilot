import { ArrowUpRight, ShieldCheck } from "lucide-react";

const SUGGESTED_PROMPTS = [
  "Why are UPI transactions failing?",
  "Explain payment gateway routing.",
  "What causes a drop in transaction success rate?",
  "How does a payment switch work?",
];

interface WelcomeScreenProps {
  onSelectPrompt: (prompt: string) => void;
}

export function WelcomeScreen({ onSelectPrompt }: WelcomeScreenProps) {
  return (
    <div className="mx-auto flex max-w-2xl flex-1 flex-col items-center justify-center px-4 py-12 text-center">
      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl border border-border bg-card shadow-sm">
        <ShieldCheck className="h-6 w-6 text-slate-800" />
      </div>

      <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
        Your Payment Operations Copilot
      </h1>
      <p className="mt-3 max-w-xl text-sm leading-relaxed text-muted-foreground sm:text-base">
        Investigate payment issues, analyze transaction performance, and
        understand what&apos;s happening across your payment infrastructure.
      </p>

      <div className="mt-8 grid w-full grid-cols-1 gap-3 sm:grid-cols-2">
        {SUGGESTED_PROMPTS.map((prompt) => (
          <button
            key={prompt}
            type="button"
            onClick={() => onSelectPrompt(prompt)}
            className="group flex items-start justify-between gap-3 rounded-xl border border-border bg-card p-4 text-left text-sm font-medium text-foreground shadow-sm transition hover:border-slate-300 hover:bg-muted/50"
          >
            <span className="leading-snug">{prompt}</span>
            <ArrowUpRight className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-foreground" />
          </button>
        ))}
      </div>
    </div>
  );
}

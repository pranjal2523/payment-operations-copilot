import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { WelcomeScreen } from "@/components/chat/WelcomeScreen";
import { ModelSelector } from "@/components/chat/ModelSelector";
import { ActivityTimeline } from "@/components/chat/ActivityTimeline";
import { parseSSEFrame } from "@/services/chatStream";
import type { ModelInfo } from "@/types/chat";

describe("WelcomeScreen", () => {
  it("renders title, subtitle, and clickable suggested prompts", () => {
    const onSelect = vi.fn();
    render(<WelcomeScreen onSelectPrompt={onSelect} />);

    expect(
      screen.getByText("Your Payment Operations Copilot"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Investigate payment issues, analyze transaction performance/i),
    ).toBeInTheDocument();

    const promptBtn = screen.getByRole("button", {
      name: /Why are UPI transactions failing\?/i,
    });
    fireEvent.click(promptBtn);
    expect(onSelect).toHaveBeenCalledWith("Why are UPI transactions failing?");
  });
});

describe("ModelSelector", () => {
  it("lists models and disables unconfigured ones", () => {
    const models: ModelInfo[] = [
      {
        id: "openai:gpt-4o-mini",
        provider: "openai",
        model_name: "gpt-4o-mini",
        display_name: "OpenAI · gpt-4o-mini",
        available: true,
        supports_streaming: true,
        is_default: true,
      },
      {
        id: "anthropic:claude-3-5-sonnet-latest",
        provider: "anthropic",
        model_name: "claude-3-5-sonnet-latest",
        display_name: "Claude · claude-3-5-sonnet-latest",
        available: false,
        supports_streaming: true,
        is_default: false,
      },
    ];

    const onSelect = vi.fn();
    render(
      <ModelSelector
        models={models}
        selectedModel="openai:gpt-4o-mini"
        onSelectModel={onSelect}
      />,
    );

    const claudeOption = screen.getByRole("option", {
      name: /Claude · claude-3-5-sonnet-latest \(Not configured\)/i,
    }) as HTMLOptionElement;
    expect(claudeOption.disabled).toBe(true);
  });
});

describe("ActivityTimeline & SSE parser", () => {
  it("renders real activity steps and parses SSE frames", () => {
    render(
      <ActivityTimeline
        isStreaming={true}
        steps={[
          {
            step: "preparing_request",
            label: "Preparing your request",
            status: "completed",
          },
          {
            step: "generating_response",
            label: "Generating response",
            status: "in_progress",
          },
        ]}
      />,
    );

    expect(screen.getByText("Preparing your request")).toBeInTheDocument();
    expect(screen.getAllByText("Generating response").length).toBeGreaterThanOrEqual(1);

    const parsed = parseSSEFrame('event: delta\ndata: {"text":"UPI "}');
    expect(parsed).toEqual({ event: "delta", data: { text: "UPI " } });
  });
});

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
  it("defaults to the Qwen Bedrock model and shows available options", () => {
    const models: ModelInfo[] = [
      {
        id: "qwen.qwen3-32b-v1:0",
        provider: "qwen",
        model_name: "qwen.qwen3-32b-v1:0",
        display_name: "Qwen · Qwen3 32B",
        available: true,
        supports_streaming: true,
        is_default: true,
      },
      {
        id: "amazon.nova-lite-v1:0",
        provider: "amazon",
        model_name: "amazon.nova-lite-v1:0",
        display_name: "Amazon · Nova Lite",
        available: false,
        supports_streaming: true,
        is_default: false,
      },
    ];

    const onSelect = vi.fn();
    render(
      <ModelSelector
        models={models}
        selectedModel={null}
        onSelectModel={onSelect}
      />,
    );

    const select = screen.getByLabelText("Select AWS Bedrock model") as HTMLSelectElement;
    expect(select.value).toBe("qwen.qwen3-32b-v1:0");

    const novaOption = screen.getByRole("option", {
      name: /Amazon · Nova Lite \(AWS not configured\)/i,
    }) as HTMLOptionElement;
    expect(novaOption.disabled).toBe(true);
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

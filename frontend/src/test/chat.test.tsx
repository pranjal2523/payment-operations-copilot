import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { WelcomeScreen } from "@/components/chat/WelcomeScreen";
import { ChatInput } from "@/components/chat/ChatInput";
import { ChatMessageItem } from "@/components/chat/ChatMessageItem";
import { ActivityTimeline } from "@/components/chat/ActivityTimeline";
import { parseSSEFrame } from "@/services/chatStream";

it("renders REQ-029 source snapshots from the completion event", () => {
  const citation = {
    id: "S1", file_name: "Policy.pdf", page: 3, heading: null,
    chunk_index: 2, excerpt: "Allow three working days.",
  };
  const parsed = parseSSEFrame(`event: completed\ndata: ${JSON.stringify({
    citations: [citation],
  })}`);
  if (parsed?.event !== "completed") throw new Error("Missing completion");
  render(<ChatMessageItem message={{
    id: "m1", conversation_id: "c1", role: "assistant", content: "Three days [S1].",
    created_at: "2026-12-19", citations: parsed.data.citations,
  }} />);
  expect(screen.getByRole("region", { name: "Sources" })).toHaveTextContent("Page 3");
  fireEvent.click(screen.getByText("Policy.pdf", { exact: false }));
  expect(screen.getByText("Allow three working days.").closest("details")).toHaveAttribute("open");
});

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

describe("ChatInput", () => {
  it("displays Gemini label and submits on Enter", () => {
    const onSend = vi.fn();
    const onStop = vi.fn();
    render(
      <ChatInput
        modelLabel="Gemini · gemini-3.5-flash-lite"
        isStreaming={false}
        onSend={onSend}
        onStop={onStop}
      />,
    );

    expect(screen.getByText("Gemini · gemini-3.5-flash-lite")).toBeInTheDocument();

    const input = screen.getByLabelText("Chat message input");
    fireEvent.change(input, { target: { value: "Explain UPI" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: false });
    expect(onSend).toHaveBeenCalledWith("Explain UPI");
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

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import MessageList from "./MessageList";

describe("assistant Markdown", () => {
  const answer = { id: "answer", role: "assistant" as const, content: "The cost is $5." };

  it("preserves literal currency in history even while another session loads", () => {
    const html = renderToStaticMarkup(<MessageList messages={[answer]} isLoading />);

    expect(html).toContain("<p>The cost is $5.</p>");
    expect(html).not.toContain('class="katex"');
  });

  it("preserves literal currency while the answer streams and after it completes", () => {
    const partial = renderToStaticMarkup(
      <MessageList messages={[{ ...answer, isStreaming: true }]} />,
    );
    const final = renderToStaticMarkup(<MessageList messages={[answer]} />);

    expect(partial).toContain("<p>The cost is $5.</p>");
    expect(partial).not.toContain('class="katex"');
    expect(final).toContain("<p>The cost is $5.</p>");
    expect(final).not.toContain('class="katex"');
  });

  it("keeps the loading status through whitespace and shows a caret with the first text", () => {
    const waiting = renderToStaticMarkup(
      <MessageList messages={[{ ...answer, content: " \n", isStreaming: true }]} isLoading />,
    );
    const partial = renderToStaticMarkup(
      <MessageList messages={[{ ...answer, isStreaming: true }]} />,
    );

    expect(waiting).toContain("Generating response…");
    expect(partial).toMatch(/<span class="puq-cursor[^"]*" aria-hidden="true"/);
    expect(renderToStaticMarkup(<MessageList messages={[answer]} />)).not.toContain("puq-cursor");
  });

  it("preserves complete inline math, block math, and fenced code", () => {
    const html = renderToStaticMarkup(<MessageList messages={[{
      ...answer,
      content: "Inline $x+1$.\n\n$$\ny^2\n$$\n\n```\n$5\n```",
    }]} />);

    expect(html.match(/class="katex"/g)).toHaveLength(2);
    expect(html).toContain('class="katex-display"');
    expect(html).toMatch(/<pre><code[^>]*>\$5\n<\/code><\/pre>/);
  });
});

describe("combined answer", () => {
  const response = {
    type: "rag" as const,
    text: "Attention weighs tokens [0].",
    video_url: ["https://youtu.be/a"], title: ["Attention"], filename: ["a.txt"],
    start_timestamp: ["00:00:01"], end_timestamp: ["00:01:00"], confidence: ["medium" as const],
  };
  const quizzes = [{ question: "What scales the scores?", options: ["d_k", "n"], correct_answer: "d_k" }];
  const render = (extra: object) => renderToStaticMarkup(<MessageList messages={[{
    id: "team", role: "assistant", content: response.text, response: { ...response, ...extra },
  }]} />);

  it("shows the quiz under the Markdown answer", () => {
    const html = render({ quizzes });

    expect(html.indexOf("Attention weighs tokens")).toBeGreaterThan(-1);
    expect(html.indexOf("What scales the scores?")).toBeGreaterThan(html.indexOf("Attention weighs tokens"));
  });

  it("shows no quiz for an ordinary lecture answer", () => {
    expect(render({})).not.toContain("What scales the scores?");
  });
});

describe("study notes action", () => {
  const response = {
    type: "direct" as const,
    text: "The formula is $x^2$.",
    video_url: [], title: [], filename: [], start_timestamp: [], end_timestamp: [], confidence: [],
  };
  const answer = { id: "final", role: "assistant" as const, content: response.text, response };

  it("offers a labeled button on a completed answer even while another reply loads", () => {
    const html = renderToStaticMarkup(<MessageList messages={[
      answer,
      { id: "pending", role: "assistant", content: "", isStreaming: true },
    ]} isLoading />);

    expect(html).toMatch(/<button[^>]*type="button"[^>]*>.*?Download notes<\/button>/);
    expect(html.match(/Download notes/g)).toHaveLength(1);
  });

  it.each([
    ["user message", { ...answer, role: "user" as const }],
    ["stream", { ...answer, isStreaming: true }],
    ["error", { ...answer, response: { ...response, type: "error" as const } }],
    ["empty answer", { ...answer, content: " \u200b" }],
    ["synthetic or typewriter message", { ...answer, response: undefined }],
  ])("hides the action for a %s", (_, message) => {
    const html = renderToStaticMarkup(<MessageList messages={[message]} />);

    expect(html).not.toContain("Download notes");
  });

  it("shows feedback controls only on completed answers with a server message id", () => {
    const noopSave = async () => {};
    const noopRemove = async () => {};
    const html = renderToStaticMarkup(
      <MessageList
        messages={[
          { ...answer, messageId: "msg-1" },
          { ...answer, id: "no-id" },
          { ...answer, id: "stream", messageId: "msg-2", isStreaming: true },
          { ...answer, id: "err", messageId: "msg-3", response: { ...response, type: "error" as const } },
        ]}
        onFeedbackSave={noopSave}
        onFeedbackRemove={noopRemove}
      />,
    );

    expect(html.match(/aria-label="Helpful"/g)).toHaveLength(1);
    expect(html.match(/aria-label="Not helpful"/g)).toHaveLength(1);
  });
});

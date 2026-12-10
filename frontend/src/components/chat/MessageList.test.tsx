import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import MessageList, { getMessageAnimationDelay } from "./MessageList";

describe("getMessageAnimationDelay", () => {
  it("does not delay new chat bubbles based on history length", () => {
    expect(getMessageAnimationDelay()).toBe("0ms");
  });
});

describe("assistant Markdown", () => {
  const answer = { id: "answer", role: "assistant" as const, content: "Chi phí là $5." };

  it("preserves literal currency in history even while another session loads", () => {
    const html = renderToStaticMarkup(<MessageList messages={[answer]} isLoading />);

    expect(html).toContain("<p>Chi phí là $5.</p>");
    expect(html).not.toContain('class="katex"');
  });

  it("preserves literal currency while the answer streams and after it completes", () => {
    const partial = renderToStaticMarkup(
      <MessageList messages={[{ ...answer, isStreaming: true }]} />,
    );
    const final = renderToStaticMarkup(<MessageList messages={[answer]} />);

    expect(partial).toContain("<p>Chi phí là $5.</p>");
    expect(partial).not.toContain('class="katex"');
    expect(final).toContain("<p>Chi phí là $5.</p>");
    expect(final).not.toContain('class="katex"');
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

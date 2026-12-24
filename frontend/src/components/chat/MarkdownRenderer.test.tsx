import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { normalizeRagResponse } from "../../lib/api/chat";
import MarkdownRenderer from "./MarkdownRenderer";

it.each([
  ["metadata", "Read [0]."],
  ["context", "Read [0]."],
  ["metadata", "> See [https://example.test/a].\n> Read [0]."],
  ["context", "> See [https://example.test/a].\n> Read [0]."],
])("renders the indexed citation from %s in %s", (source, content) => {
  const url = "https://example.test/video";
  const props = source === "metadata"
    ? { response: normalizeRagResponse({ type: "rag", text: content, video_url: [url] }) }
    : { tempContext: [{ video_url: url }] };

  const html = renderToStaticMarkup(<MarkdownRenderer content={content} {...props} />);

  expect(html).toContain(`Read <a href="${url}" target="_blank" rel="noreferrer">[0]</a>`);
});

it.each([
  ["http", "http://attacker.test/a.png?q=secret", "http://attacker.test/a.png?q=secret"],
  ["https", "https://attacker.test/a.png?q=secret", "https://attacker.test/a.png?q=secret"],
  ["protocol-relative", "//attacker.test/a.png?q=secret", "https://attacker.test/a.png?q=secret"],
])("shows a link instead of loading an %s image", (_kind, src, href) => {
  for (const content of [`![Plot](${src})`, `![Plot][ref]\n\n[ref]: ${src}`]) {
    const html = renderToStaticMarkup(<MarkdownRenderer content={content} />);

    expect(html).not.toContain("<img");
    expect(html).toContain(`<a href="${href}" target="_blank" rel="noreferrer">Plot (attacker.test)</a>`);
  }
});

it.each([
  ["![Plot](data:image/png;base64,iVBORw0KGgo=)", "<p>Plot</p>"],
  ["![](/logo.png)", "<p>Image</p>"],
  ["[![Plot](https://attacker.test/a.png)](https://example.test/page)",
    '<p><a href="https://example.test/page" target="_blank" rel="noreferrer">Plot</a></p>'],
])("shows only text for an image that gets no link of its own in %s", (content, expected) => {
  const html = renderToStaticMarkup(<MarkdownRenderer content={content} />);

  expect(html).not.toContain("<img");
  expect(html).toContain(expected);
});

it.each([
  ["raw HTML", '<img src="https://attacker.test/a.png">'],
  ["KaTeX", String.raw`$\includegraphics{https://attacker.test/a.png}$`],
])("creates no image element from %s", (_kind, content) => {
  expect(renderToStaticMarkup(<MarkdownRenderer content={content} />)).not.toContain("<img");
});

it("keeps the host readable after a direction override in the alt text", () => {
  const html = renderToStaticMarkup(<MarkdownRenderer content={"![\u202ePlot](https://attacker.test/a.png)"} />);

  expect(html).toContain(">Plot (attacker.test)</a>");
});

it("renders unfinished display math as source until the math fence closes", () => {
  const partial = String.raw`Derivative $x^2$.

> $$
> \frac{1}{x}`;
  const render = (content: string) =>
    renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming />);

  expect(render(partial)).toContain(String.raw`\frac{1}{x}</code>`);
  expect(render(partial)).toContain('class="katex"');
  expect(render(partial)).not.toContain('class="katex-display"');
  expect(render(partial + "\n> $$\n")).toContain('class="katex-display"');
});

it("keeps Markdown delimiters literal in streaming fenced code", () => {
  const content = "```python\nprint(2 ** 3, `a`)\n**b";
  const html = renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming />);

  expect(html.replace(/<[^>]+>/g, "")).toContain("**b");
  expect(html).not.toContain("<strong>");
  expect(html).toContain('aria-label="Copy code"');
});

it.each([
  ["**Step 1", "\ncontinue", "**", "<strong>Step 1\ncontinue</strong>"],
  ["> **Step 1", "\n> continue", "**", "<strong>Step 1\ncontinue</strong>"],
  ["Call `np", "\n.mean()", "`", "Call <code>np .mean()</code>"],
  ["- Call `np", "\n  .mean()", "`", "Call <code>np .mean()</code>"],
  ["**Section A, ", "**Section B", "**", "**Section A, <strong>Section B</strong>"],
])("follows the inline parser across consecutive frames starting with %j", (first, next, closer, expected) => {
  const render = (content: string, isStreaming: boolean) =>
    renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming={isStreaming} />);

  for (const frame of [first, first + next]) {
    expect(render(frame, true)).toBe(render(frame, false));
  }

  const complete = first + next + closer;
  expect(render(complete, true)).toContain(expected);
  expect(render(complete, true)).toBe(render(complete, false));
});

it.each(["metadata", "context"])("keeps a parsed citation from %s beside a literal backtick", (source) => {
  const text = "The symbol ` is called a backtick.";
  const url = "https://example.test/video";
  const props = source === "metadata"
    ? { response: normalizeRagResponse({ type: "rag", text, video_url: [url] }) }
    : { tempContext: [{ video_url: url }] };
  const render = (content: string) =>
    renderToStaticMarkup(<MarkdownRenderer content={content} {...props} isStreaming />);

  expect(render(text)).toContain(text);
  expect(render(text + " Source [0].")).toContain(
    text + ' Source <a href="https://example.test/video" target="_blank" rel="noreferrer">[0]</a>.',
  );
});

it.each([
  ["Use ``a `b", "``", "Use <code>a `b</code>"],
  ["**mark \\* star", "**", "<strong>mark * star</strong>"],
  ["Use `__init__", "`", "Use <code>__init__</code>"],
  ["Use ``a `b` c", "``", "Use <code>a `b` c</code>"],
  ["> Code\n> **Use `__init__", "`**", "<strong>Use <code>__init__</code></strong>"],
])("keeps parser output until the delimiter closes in %s", (partial, closing, expected) => {
  expect(renderToStaticMarkup(<MarkdownRenderer content={partial} isStreaming />))
    .toBe(renderToStaticMarkup(<MarkdownRenderer content={partial} />));
  expect(renderToStaticMarkup(<MarkdownRenderer content={partial + closing} isStreaming />)).toContain(expected);
});

it.each([
  "Symbol **\n\n",
  "Symbol `\r\n\r\n",
  "> Symbol **\n>\n",
  "- Symbol `\n  \n",
  "## Symbol **\n",
])("keeps literal delimiters in closed blocks in %j", (content) => {
  expect(renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming />))
    .toBe(renderToStaticMarkup(<MarkdownRenderer content={content} />));
});

it.each([
  ["$$", "$$"],
  ["```math", "```"],
  ["~~~math", "~~~"],
])("waits for a parser-recognized closing fence for %s", (opening, fence) => {
  const render = (content: string, isStreaming = true) =>
    renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming={isStreaming} />);
  for (const falseClose of [`    ${fence}`, `> ${fence}`]) {
    const partial = `${opening}\nx+1\n${falseClose}`;
    expect(render(partial)).toContain("<pre><code>x+1\n");
    expect(render(partial + "\n+2")).toContain("<pre><code>x+1\n");
    const complete = `${partial}\n${fence}\n`;
    expect(render(complete)).toBe(render(complete, false));
  }

  const nested = `- > ${opening}\n  > x+1`;
  expect(render(nested)).toContain("<pre><code>x+1");
  expect(render(`${nested}\n  > ${fence}\n`)).toContain('class="katex-display"');
});

it.each([
  ["$$", "$$"],
  ["```math", "```"],
  ["~~~math", "~~~"],
])("waits for the closing line or container to settle for %s", (opening, fence) => {
  const render = (content: string, isStreaming = true) =>
    renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming={isStreaming} />);
  const pending = opening + "\nx+1\n" + fence;
  expect(render(pending)).toContain("<pre><code>x+1");
  expect(render(pending + "+2")).toContain("<pre><code>x+1");
  expect(render(pending + "\r\n")).toContain('class="katex-display"');
  expect(render(pending, false)).toContain('class="katex-display"');

  const quoted = "> " + opening + "\n> x+1";
  expect(render(quoted + "\n")).toContain("<pre><code>x+1");
  expect(render(quoted + "\n> ")).toContain("<pre><code>x+1");
  expect(render(quoted + "\n\n")).toContain('class="katex-display"');
  expect(render(quoted + "\n\nNext.")).toContain('class="katex-display"');
  const listed = "- " + opening + "\n  x+1";
  expect(render(listed + "\n\n")).toContain("<pre><code>x+1");
  expect(render(listed + "\n- Next.")).toContain('class="katex-display"');
});

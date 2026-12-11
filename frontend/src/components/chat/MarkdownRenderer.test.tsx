import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { normalizeRagResponse } from "../../lib/api/chat";
import MarkdownRenderer from "./MarkdownRenderer";

it.each([
  ["metadata", "Đọc [0]."],
  ["context", "Đọc [0]."],
  ["metadata", "> Xem [https://example.test/a].\n> Đọc [0]."],
  ["context", "> Xem [https://example.test/a].\n> Đọc [0]."],
])("renders the indexed citation from %s in %s", (source, content) => {
  const url = "https://example.test/video";
  const props = source === "metadata"
    ? { response: normalizeRagResponse({ type: "rag", text: content, video_url: [url] }) }
    : { tempContext: [{ video_url: url }] };

  const html = renderToStaticMarkup(<MarkdownRenderer content={content} {...props} />);

  expect(html).toContain(`Đọc <a href="${url}" target="_blank" rel="noreferrer">[0]</a>`);
});

it("renders unfinished display math as source until the math fence closes", () => {
  const partial = String.raw`Đạo hàm $x^2$.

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
  expect(html).toContain('aria-label="Sao chép mã"');
});

it.each([
  ["**Bước 1", "\nlàm tiếp", "**", "<strong>Bước 1\nlàm tiếp</strong>"],
  ["> **Bước 1", "\n> làm tiếp", "**", "<strong>Bước 1\nlàm tiếp</strong>"],
  ["Gọi `np", "\n.mean()", "`", "Gọi <code>np .mean()</code>"],
  ["- Gọi `np", "\n  .mean()", "`", "Gọi <code>np .mean()</code>"],
  ["**Mục A, ", "**Mục B", "**", "**Mục A, <strong>Mục B</strong>"],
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
  const text = "Ký hiệu ` được gọi là backtick.";
  const url = "https://example.test/video";
  const props = source === "metadata"
    ? { response: normalizeRagResponse({ type: "rag", text, video_url: [url] }) }
    : { tempContext: [{ video_url: url }] };
  const render = (content: string) =>
    renderToStaticMarkup(<MarkdownRenderer content={content} {...props} isStreaming />);

  expect(render(text)).toContain(text);
  expect(render(text + " Nguồn [0].")).toContain(
    text + ' Nguồn <a href="https://example.test/video" target="_blank" rel="noreferrer">[0]</a>.',
  );
});

it.each([
  ["Dùng ``a `b", "``", "Dùng <code>a `b</code>"],
  ["**dấu \\* sao", "**", "<strong>dấu * sao</strong>"],
  ["Dùng `__init__", "`", "Dùng <code>__init__</code>"],
  ["Dùng ``a `b` c", "``", "Dùng <code>a `b` c</code>"],
  ["> Mã\n> **Dùng `__init__", "`**", "<strong>Dùng <code>__init__</code></strong>"],
])("keeps parser output until the delimiter closes in %s", (partial, closing, expected) => {
  expect(renderToStaticMarkup(<MarkdownRenderer content={partial} isStreaming />))
    .toBe(renderToStaticMarkup(<MarkdownRenderer content={partial} />));
  expect(renderToStaticMarkup(<MarkdownRenderer content={partial + closing} isStreaming />)).toContain(expected);
});

it.each([
  "Ký hiệu **\n\n",
  "Ký hiệu `\r\n\r\n",
  "> Ký hiệu **\n>\n",
  "- Ký hiệu `\n  \n",
  "## Ký hiệu **\n",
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
  expect(render(quoted + "\n\nTiếp theo.")).toContain('class="katex-display"');
  const listed = "- " + opening + "\n  x+1";
  expect(render(listed + "\n\n")).toContain("<pre><code>x+1");
  expect(render(listed + "\n- Tiếp theo.")).toContain('class="katex-display"');
});

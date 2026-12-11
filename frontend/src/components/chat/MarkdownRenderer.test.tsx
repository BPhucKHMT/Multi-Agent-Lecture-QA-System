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
  expect(render(partial + "\n> $$")).toContain('class="katex-display"');
});

it("keeps bold and inline code stable while their closing delimiter is still streaming", () => {
  const render = (content: string, isStreaming = true) =>
    renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming={isStreaming} />);
  const strip = (html: string) => html.replace(/<[^>]+>/g, "");

  const boldPartial = render("Kết luận: **Định lý");
  expect(boldPartial).toContain("<strong>Định lý</strong>");
  expect(strip(boldPartial)).not.toContain("**");
  expect(render("Kết luận: **Định lý Lagrange**")).toContain("<strong>Định lý Lagrange</strong>");

  const codePartial = render("Gọi `np.mean(**x");
  expect(codePartial).toContain("<code>np.mean(**x</code>");
  expect(render("Gọi `np.mean(**x)`")).toContain("<code>np.mean(**x)</code>");

  const fenced = render("```python\nprint(2 ** 3, `a`)\n**b");
  expect(strip(fenced)).toContain("**b");
  expect(fenced).not.toContain("<strong>");
  expect(render("Tính 2 ** 3")).toContain("2 ** 3");
  expect(render("Hoàn tất: **Định lý", false)).toContain("**Định lý");

  for (const literalTail of ["Ta có x**2 và **đúng** rồi", "Ta có \\*\\*x", "Ta có ***x", "Ta có \\`x"]) {
    expect(render(literalTail)).toBe(render(literalTail, false));
  }
  expect(render("Ta có x**2 và **đúng")).toContain("x**2 và <strong>đúng</strong>");
});

it.each([
  ["Kết luận: **Dùng `np", "<strong>Dùng <code>np</code></strong>"],
  ["Giá 5\\$ và **Định lý", "Giá 5$ và <strong>Định lý</strong>"],
  ["A &amp; **B", "A &amp; <strong>B</strong>"],
])("keeps an opening delimiter stable in %s", (content, expected) => {
  const html = renderToStaticMarkup(<MarkdownRenderer content={content} isStreaming />);

  expect(html).toContain(expected);
});

it.each([
  ["Dùng `__init__", "`", "Dùng <code>__init__</code>"],
  ["Dùng ``a `b", "``", "Dùng <code>a `b</code>"],
  ["Dùng ``a `b` c", "``", "Dùng <code>a `b` c</code>"],
  ["**dấu \\* sao", "**", "<strong>dấu * sao</strong>"],
  ["> Mã\n> **Dùng `__init__", "`**", "<strong>Dùng <code>__init__</code></strong>"],
])("renders the same inline content before and after closing %s", (partial, closing, expected) => {
  expect(renderToStaticMarkup(<MarkdownRenderer content={partial} isStreaming />)).toContain(expected);
  expect(renderToStaticMarkup(<MarkdownRenderer content={partial + closing} />)).toContain(expected);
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
    expect(render(`${partial}\n${fence}`)).toBe(render(`${partial}\n${fence}`, false));
  }

  const nested = `- > ${opening}\n  > x+1`;
  expect(render(nested)).toContain("<pre><code>x+1");
  expect(render(`${nested}\n  > ${fence}`)).toContain('class="katex-display"');
});

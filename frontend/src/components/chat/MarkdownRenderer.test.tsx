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

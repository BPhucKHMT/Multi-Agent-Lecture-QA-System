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

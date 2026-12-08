import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { normalizeRagResponse } from "../../lib/api/chat";
import MarkdownRenderer from "./MarkdownRenderer";

it.each(["metadata", "context"])("renders literal dollar prose and a citation from %s", (source) => {
  const url = "https://example.test/video?price=$5";
  const text = "Giá $5, đọc [0].\n\nDùng $a[42]$ và xem https://example.test/items[42]/details.";
  const props = source === "metadata"
    ? { response: normalizeRagResponse({ type: "rag", text, video_url: [url] }) }
    : { tempContext: [{ video_url: url }] };
  const html = renderToStaticMarkup(<MarkdownRenderer content={text} {...props} />);

  expect(html).toContain('Giá $5, đọc <a href="https://example.test/video?price=$5" target="_blank" rel="noreferrer">[0]</a>');
  expect(html).toContain('<a href="https://example.test/items%5B42%5D/details"');
  expect(html.match(/class="katex"/g)).toHaveLength(1);
});

it.each(["", " Xem [https://example.test/lecture]"])(
  "links only the literal prose marker beside escaped markers and an authored pseudo-link (%s)",
  (autolink) => {
    const url = "https://example.test/video?price=$5";
    const text = `> \\[0] và &#91;0]${autolink}\n> rồi đọc [0]. [Tài liệu khác](cite:0)`;
    const response = normalizeRagResponse({ type: "rag", text, video_url: [url] });
    const html = renderToStaticMarkup(<MarkdownRenderer content={text} response={response} />);

    expect(html).toContain("[0] và [0]");
    expect(html).toContain('rồi đọc <a href="https://example.test/video?price=$5" target="_blank" rel="noreferrer">[0]</a>');
    expect(html).toContain('<a href="" target="_blank" rel="noreferrer">Tài liệu khác</a>');
    if (autolink) expect(html).toContain('<a href="https://example.test/lecture"');
  },
);

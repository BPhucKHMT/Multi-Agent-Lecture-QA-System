import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { buildStudyNotes } from "./studyNotes";
import type { RagResponse } from "../../types/rag";

const response: RagResponse = {
  type: "rag",
  text: "Văn bản nội bộ",
  video_url: ["https://youtu.be/video(a)?t=2", "https://youtu.be/unused"],
  title: ["Bài [giảng] *mẫu*\n<b>", "Nguồn không được dẫn"],
  filename: ["internal.txt", "unused.txt"],
  start_timestamp: ["00:01:05", "00:00:30"],
  end_timestamp: ["00:02:00", "00:00:45"],
  confidence: ["high", "low"],
};

describe("buildStudyNotes", () => {
  it("preserves answer Markdown and math and links each cited lecture once", () => {
    const content = "## Bài học\n\n    mã ví dụ\n\n**Công thức** $x^2$ [0], xem lại [0].";
    const notes = buildStudyNotes(content, response);

    expect(notes).toBe(
      content + "\n\n## Nguồn tham khảo\n\n"
      + "- [\\[0\\] Bài \\[giảng\\] \\*mẫu\\* \\<b\\> · 00:01:05](<https://youtu.be/video(a)?t=65>)\n",
    );
  });

  it("keeps the leading BOM and exports a citation at the end of the answer", () => {
    const content = "\uFEFFXem [0]";
    const notes = buildStudyNotes(content, response);

    expect(notes.startsWith(content)).toBe(true);
    expect(notes).toContain("## Nguồn tham khảo\n\n- [\\[0\\]");
  });

  it.each(["Chào bạn!", "```python\nrows[0]\n```", "`rows[0]`", "Chỉ có [2]."])("exports %s without an empty references section", (content) => {
    expect(buildStudyNotes(content, { ...response, type: "coding" })).toBe(content);
  });

  it.each([
    ["````python\nrows[1]\n```", "````"],
    ["  ~~~python\r\nrows[1]\r\n~~~ chưa đóng", "~~~"],
    ["$$\nx[1]^2", "$$"],
  ])("closes the unfinished fence %s before appending references", (code, fence) => {
    const content = `Xem [0].\n\n${code}`;
    const notes = buildStudyNotes(content, response);

    expect(notes).toContain(`${content}\n${fence}\n\n## Nguồn tham khảo\n\n- [\\[0\\]`);
    expect(notes).not.toContain("https://youtu.be/unused");
  });

  it("adds references after an already closed fence without adding another fence", () => {
    const content = "Xem [0].\n\n```python\nrows[1]\n````";

    expect(buildStudyNotes(content, response)).toContain(`${content}\n\n## Nguồn tham khảo`);
  });

  it("closes an unfinished fence after a leading BOM before adding Math sections", () => {
    const content = "\uFEFF```python\nrows[0]";
    const notes = buildStudyNotes(content, {
      ...response,
      type: "math",
      math_data: {
        goal: "Giải phương trình",
        steps: [],
        verification: { status: "success", details: "Đúng" },
      },
    });

    expect(notes.startsWith(content + "\n```\n\n## Mục tiêu giải quyết")).toBe(true);
  });

  it.each([
    ["answer", 0], ["step", 0], ["verification", 0],
    ["answer", 1], ["step", 2], ["verification", 3],
  ])("keeps later sections outside an unfinished pre block in the %s with %i leading spaces", (section, indent) => {
    const pre = `${" ".repeat(indent)}<PRE class="example">\nx = 2`;
    const content = section === "answer" ? `Xem [0].\n\n${pre}` : "Xem [0].";
    const notes = buildStudyNotes(content, {
      ...response,
      type: "math",
      math_data: {
        goal: "Giải phương trình",
        steps: [
          { title: "Biến đổi", content: section === "step" ? pre : "Chuyển vế" },
          { title: "Kết quả", content: "$x = 2$" },
        ],
        verification: { status: "success", details: section === "verification" ? pre : "Đúng" },
      },
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, null, notes));

    expect(notes.startsWith(content)).toBe(true);
    expect(notes).toContain(`${pre}\n</pre>\n\n`);
    expect(html).toContain("<h2>Mục tiêu giải quyết</h2>");
    expect(html).toContain("<h3>Bước 2 · Kết quả</h3>");
    expect(html).toContain("<h2>Đã kiểm chứng bằng Sympy</h2>");
    expect(html).toContain("<h2>Nguồn tham khảo</h2>");
  });

  it("includes only validated explicit HTTP(S) sources", () => {
    const content = "Xem [0], [1], [2], [3], [4], [5], [6] và [7].";
    const notes = buildStudyNotes(content, {
      ...response,
      video_url: ["javascript:123", "ftp://example.test", "https:///lecture", "https://bad host", "", "example.test:8443/bai-giang", "//example.test/lecture", "https://example.test:8443/bai-giang"],
    });

    expect(notes).toBe(
      content + "\n\n## Nguồn tham khảo\n\n- [\\[7\\] Video bài giảng](<https://example.test:8443/bai-giang>)\n",
    );
  });

  it("preserves literal character reference text in exported lecture destinations", () => {
    const notes = buildStudyNotes("Xem [0].", {
      ...response,
      video_url: ["https://example.test/lecture?topic=A&copy;"],
      start_timestamp: ["00:00:00"],
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, null, notes));

    expect(html).toContain('href="https://example.test/lecture?topic=A&amp;copy;"');
  });

  it("preserves the timestamped lecture link in quiz Markdown", () => {
    const question = {
      question: "Mô hình nào phù hợp?", options: ["A", "B"], video_title: "Hồi quy",
      video_url: "https://youtu.be/quiz", timestamp: "01:15",
    };
    const content = "**Câu 1:** Phần tử [0] có giá trị gì?\n\n> 📖 *Gợi ý: Xem lại [Hồi quy tại 01:15](https://youtu.be/quiz?t=75)*\n";
    expect(buildStudyNotes(content, {
      ...response,
      type: "quiz",
      quizzes: [question, question, { ...question, video_url: "javascript:123" }],
    })).toBe(content);
  });

  it("keeps the shared zero-offset citation target after a bracketed URL", () => {
    const content = "> Xem [https://example.test/items[1]/details].\n> Đọc [0].";
    const notes = buildStudyNotes(content, { ...response, start_timestamp: ["00:00:00"] });

    expect(notes).toContain(`${content}\n\n## Nguồn tham khảo`);
    expect(notes).toContain("00:00:00](<https://youtu.be/video(a)?t=2>)");
    expect(notes).not.toContain("https://youtu.be/unused");
  });

  it("keeps the citation after a bracketed URL with a query separator", () => {
    const content = "Xem [https://example.test/a?part=1&lang=vi]. Đọc [0].";

    expect(buildStudyNotes(content, response)).toBe(
      content + "\n\n## Nguồn tham khảo\n\n"
      + "- [\\[0\\] Bài \\[giảng\\] \\*mẫu\\* \\<b\\> · 00:01:05](<https://youtu.be/video(a)?t=65>)\n",
    );
  });

  it("does not turn escaped or encoded brackets near a GFM autolink into sources", () => {
    const content = "Xem [https://example.test/a]. Ký hiệu \\[1] và &#91;1&#93;.\n\nĐọc \\\\[0].";
    const notes = buildStudyNotes(content, response);

    expect(notes).toContain(`${content}\n\n## Nguồn tham khảo`);
    expect(notes).toContain("https://youtu.be/video(a)?t=65");
    expect(notes).not.toContain("https://youtu.be/unused");
  });

  it("includes the displayed Math solution and verification in the download", () => {
    const content = "Bài giải được tạo từ kết quả kiểm chứng.";
    const mathData = {
      goal: "Tính diện tích hình tròn",
      steps: [
        { title: "Công thức", content: "$$\\pi r^2$$", trace: "Nội bộ" },
        { title: "Kết luận", content: "Diện tích là $25$." },
      ],
      verification: { status: "success" as const, details: "area = 25\nradius = 5", trace: "Nội bộ" },
    };

    expect(buildStudyNotes(content, { ...response, type: "math", math_data: mathData })).toBe([
      content,
      "## Mục tiêu giải quyết\n\nTính diện tích hình tròn",
      "### Bước 1 · Công thức\n\n$$\\pi r^2$$",
      "### Bước 2 · Kết luận\n\nDiện tích là $25$.",
      "## Đã kiểm chứng bằng Sympy\n\narea = 25\nradius = 5",
    ].join("\n\n"));
  });

  it("preserves independent Math reference targets in the exported Markdown", () => {
    const content = "[Nhập môn][nguon]\n\n[nguon]: https://example.test/answer\n[answer-only]: https://example.test/extra";
    const notes = buildStudyNotes(content, {
      ...response,
      type: "math",
      math_data: {
        goal: "Tính diện tích",
        steps: [
          { title: "Công thức", content: "[Bổ đề][NGUON]\n\n[nguon]: https://example.test/lemma?topic=A&amp;copy;" },
          { title: "Kết quả", content: "![Hình][nguon] và [nguon][].\n\n[nguon]: https://example.test/diagram" },
        ],
        verification: { status: "success", details: "[nguon] và [answer-only]. [Video](https://example.test/inline?topic=A&amp;copy;)\n\n[nguon]: https://example.test/check" },
      },
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, { remarkPlugins: [remarkGfm] }, notes));

    expect(notes.startsWith(`${content}\n\n`)).toBe(true);
    expect(html).toContain('<a href="https://example.test/answer">Nhập môn</a>');
    expect(html).toContain('<a href="https://example.test/lemma?topic=A&amp;copy;">Bổ đề</a>');
    expect(html).toContain('<img src="https://example.test/diagram" alt="Hình"/>');
    expect(html).toContain('<a href="https://example.test/diagram">nguon</a>');
    expect(html).toContain('<a href="https://example.test/check">nguon</a> và [answer-only]');
    expect(html).toContain('<a href="https://example.test/inline?topic=A&amp;copy;">Video</a>');
  });

  it("keeps a Math goal literal and preserves field Markdown without definitions", () => {
    const formula = "$A=[a_{ij}]$\n\n-   Tính định thức";
    const verification = "$B=[b_{ij}]$\n\n__Đã đối chiếu__";
    const notes = buildStudyNotes("Lời giải", {
      ...response,
      type: "math",
      math_data: {
        goal: "- 5 = x",
        steps: [{ title: "Ma trận", content: formula }],
        verification: { status: "success", details: verification },
      },
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, null, notes));

    expect(notes).toContain(`### Bước 1 · Ma trận\n\n${formula}\n\n`);
    expect(notes).toContain(`## Đã kiểm chứng bằng Sympy\n\n${verification}`);
    expect(html).toContain("<p>- 5 = x</p>");
  });
});

import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { buildStudyNotes } from "./studyNotes";
import type { RagResponse } from "../../types/rag";

const response: RagResponse = {
  type: "rag",
  text: "Internal text",
  video_url: ["https://youtu.be/video(a)?t=2", "https://youtu.be/unused"],
  title: ["Sample [lecture] *title*\n<b>", "Unused source"],
  filename: ["internal.txt", "unused.txt"],
  start_timestamp: ["00:01:05", "00:00:30"],
  end_timestamp: ["00:02:00", "00:00:45"],
  confidence: ["high", "low"],
};

describe("buildStudyNotes", () => {
  it("preserves answer Markdown and math and links each cited lecture once", () => {
    const content = "## Lesson\n\n    sample code\n\n**Formula** $x^2$ [0], review [0].";
    const notes = buildStudyNotes(content, response);

    expect(notes).toBe(
      content + "\n\n## References\n\n"
      + "- [\\[0\\] Sample \\[lecture\\] \\*title\\* \\<b\\> · 00:01:05](<https://youtu.be/video(a)?t=65>)\n",
    );
  });

  it("keeps the leading BOM and exports a citation at the end of the answer", () => {
    const content = "\uFEFFSee [0]";
    const notes = buildStudyNotes(content, response);

    expect(notes.startsWith(content)).toBe(true);
    expect(notes).toContain("## References\n\n- [\\[0\\]");
  });

  it.each(["Hello!", "```python\nrows[0]\n```", "`rows[0]`", "Only [2]."])("exports %s without an empty references section", (content) => {
    expect(buildStudyNotes(content, { ...response, type: "coding" })).toBe(content);
  });

  it.each([
    ["````python\nrows[1]\n```", "````"],
    ["  ~~~python\r\nrows[1]\r\n~~~ unclosed", "~~~"],
    ["$$\nx[1]^2", "$$"],
  ])("closes the unfinished fence %s before appending references", (code, fence) => {
    const content = `See [0].\n\n${code}`;
    const notes = buildStudyNotes(content, response);

    expect(notes).toContain(`${content}\n${fence}\n\n## References\n\n- [\\[0\\]`);
    expect(notes).not.toContain("https://youtu.be/unused");
  });

  it("adds references after an already closed fence without adding another fence", () => {
    const content = "See [0].\n\n```python\nrows[1]\n````";

    expect(buildStudyNotes(content, response)).toContain(`${content}\n\n## References`);
  });

  it("closes an unfinished fence after a leading BOM before adding Math sections", () => {
    const content = "\uFEFF```python\nrows[0]";
    const notes = buildStudyNotes(content, {
      ...response,
      type: "math",
      math_data: {
        goal: "Solve equation",
        steps: [],
        verification: { status: "success", details: "Correct" },
      },
    });

    expect(notes.startsWith(content + "\n```\n\n## Problem Goal")).toBe(true);
  });

  it.each([
    ["answer", 0], ["step", 0], ["verification", 0],
    ["answer", 1], ["step", 2], ["verification", 3],
  ])("keeps later sections outside an unfinished pre block in the %s with %i leading spaces", (section, indent) => {
    const pre = `${" ".repeat(indent)}<PRE class="example">\nx = 2`;
    const content = section === "answer" ? `See [0].\n\n${pre}` : "See [0].";
    const notes = buildStudyNotes(content, {
      ...response,
      type: "math",
      math_data: {
        goal: "Solve equation",
        steps: [
          { title: "Transform", content: section === "step" ? pre : "Move terms" },
          { title: "Result", content: "$x = 2$" },
        ],
        verification: { status: "success", details: section === "verification" ? pre : "Correct" },
      },
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, null, notes));

    expect(notes.startsWith(content)).toBe(true);
    expect(notes).toContain(`${pre}\n</pre>\n\n`);
    expect(html).toContain("<h2>Problem Goal</h2>");
    expect(html).toContain("<h3>Step 2 · Result</h3>");
    expect(html).toContain("<h2>Verified with SymPy</h2>");
    expect(html).toContain("<h2>References</h2>");
  });

  it("includes only validated explicit HTTP(S) sources", () => {
    const content = "See [0], [1], [2], [3], [4], [5], [6] and [7].";
    const notes = buildStudyNotes(content, {
      ...response,
      video_url: ["javascript:123", "ftp://example.test", "https:///lecture", "https://bad host", "", "example.test:8443/lecture", "//example.test/lecture", "https://example.test:8443/lecture"],
    });

    expect(notes).toBe(
      content + "\n\n## References\n\n- [\\[7\\] Lecture video](<https://example.test:8443/lecture>)\n",
    );
  });

  it("preserves literal character reference text in exported lecture destinations", () => {
    const notes = buildStudyNotes("See [0].", {
      ...response,
      video_url: ["https://example.test/lecture?topic=A&copy;"],
      start_timestamp: ["00:00:00"],
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, null, notes));

    expect(html).toContain('href="https://example.test/lecture?topic=A&amp;copy;"');
  });

  it("preserves the timestamped lecture link in quiz Markdown", () => {
    const question = {
      question: "Which model fits?", options: ["A", "B"], video_title: "Regression",
      video_url: "https://youtu.be/quiz", timestamp: "01:15",
    };
    const content = "**Question 1:** What is element [0]?\n\n> 📖 *Hint: Review [Regression at 01:15](https://youtu.be/quiz?t=75)*\n";
    expect(buildStudyNotes(content, {
      ...response,
      type: "quiz",
      quizzes: [question, question, { ...question, video_url: "javascript:123" }],
    })).toBe(content);
  });

  it("keeps the shared zero-offset citation target after a bracketed URL", () => {
    const content = "> See [https://example.test/items[1]/details].\n> Read [0].";
    const notes = buildStudyNotes(content, { ...response, start_timestamp: ["00:00:00"] });

    expect(notes).toContain(`${content}\n\n## References`);
    expect(notes).toContain("00:00:00](<https://youtu.be/video(a)?t=2>)");
    expect(notes).not.toContain("https://youtu.be/unused");
  });

  it("keeps the citation after a bracketed URL with a query separator", () => {
    const content = "See [https://example.test/a?part=1&lang=en]. Read [0].";

    expect(buildStudyNotes(content, response)).toBe(
      content + "\n\n## References\n\n"
      + "- [\\[0\\] Sample \\[lecture\\] \\*title\\* \\<b\\> · 00:01:05](<https://youtu.be/video(a)?t=65>)\n",
    );
  });

  it("does not turn escaped or encoded brackets near a GFM autolink into sources", () => {
    const content = "See [https://example.test/a]. Symbols \\[1] and &#91;1&#93;.\n\nRead \\\\[0].";
    const notes = buildStudyNotes(content, response);

    expect(notes).toContain(`${content}\n\n## References`);
    expect(notes).toContain("https://youtu.be/video(a)?t=65");
    expect(notes).not.toContain("https://youtu.be/unused");
  });

  it("includes the displayed Math solution and verification in the download", () => {
    const content = "Solution generated from verification results.";
    const mathData = {
      goal: "Calculate the area of a circle",
      steps: [
        { title: "Formula", content: "$$\\pi r^2$$", trace: "Internal" },
        { title: "Conclusion", content: "The area is $25$." },
      ],
      verification: { status: "success" as const, details: "area = 25\nradius = 5", trace: "Internal" },
    };

    expect(buildStudyNotes(content, { ...response, type: "math", math_data: mathData })).toBe([
      content,
      "## Problem Goal\n\nCalculate the area of a circle",
      "### Step 1 · Formula\n\n$$\\pi r^2$$",
      "### Step 2 · Conclusion\n\nThe area is $25$.",
      "## Verified with SymPy\n\narea = 25\nradius = 5",
    ].join("\n\n"));
  });

  it("preserves independent Math reference targets in the exported Markdown", () => {
    const content = "[Intro][ref]\n\n[ref]: https://example.test/answer\n[answer-only]: https://example.test/extra";
    const notes = buildStudyNotes(content, {
      ...response,
      type: "math",
      math_data: {
        goal: "Calculate area",
        steps: [
          { title: "Formula", content: "[Lemma][REF]\n\n[ref]: https://example.test/lemma?topic=A&amp;copy;" },
          { title: "Result", content: "![Figure][ref] and [ref][].\n\n[ref]: https://example.test/diagram" },
        ],
        verification: { status: "success", details: "[ref] and [answer-only]. [Video](https://example.test/inline?topic=A&amp;copy;)\n\n[ref]: https://example.test/check" },
      },
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, { remarkPlugins: [remarkGfm] }, notes));

    expect(notes.startsWith(`${content}\n\n`)).toBe(true);
    expect(html).toContain('<a href="https://example.test/answer">Intro</a>');
    expect(html).toContain('<a href="https://example.test/lemma?topic=A&amp;copy;">Lemma</a>');
    expect(html).toContain('<img src="https://example.test/diagram" alt="Figure"/>');
    expect(html).toContain('<a href="https://example.test/diagram">ref</a>');
    expect(html).toContain('<a href="https://example.test/check">ref</a> and [answer-only]');
    expect(html).toContain('<a href="https://example.test/inline?topic=A&amp;copy;">Video</a>');
  });

  it("keeps a Math goal literal and preserves field Markdown without definitions", () => {
    const formula = "$A=[a_{ij}]$\n\n-   Calculate determinant";
    const verification = "$B=[b_{ij}]$\n\n__Verified__";
    const notes = buildStudyNotes("Solution", {
      ...response,
      type: "math",
      math_data: {
        goal: "- 5 = x",
        steps: [{ title: "Matrix", content: formula }],
        verification: { status: "success", details: verification },
      },
    });
    const html = renderToStaticMarkup(createElement(ReactMarkdown, null, notes));

    expect(notes).toContain(`### Step 1 · Matrix\n\n${formula}\n\n`);
    expect(notes).toContain(`## Verified with SymPy\n\n${verification}`);
    expect(html).toContain("<p>- 5 = x</p>");
  });
});

it("includes the quiz of a combined answer before the references", () => {
  const notes = buildStudyNotes("See [0].", { ...response, quiz_text: "### Quiz\n**Question 1:** Why?" });

  expect(notes).toContain("See [0].\n\n### Quiz\n**Question 1:** Why?\n\n## References");
});

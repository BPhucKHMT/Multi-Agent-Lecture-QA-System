import { describe, expect, it } from "vitest";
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

  it("downloads the answer and a localized source notice when nothing is cited", () => {
    expect(buildStudyNotes("Chào bạn!", response)).toBe(
      "Chào bạn!\n\n## Nguồn tham khảo\n\nKhông có nguồn bài giảng được liên kết.\n",
    );
  });

  it("keeps the answer when cited URLs are unsupported, malformed or missing", () => {
    const content = "Xem [0], [1], [2], [3], [4] và [5].";
    const notes = buildStudyNotes(content, {
      ...response,
      video_url: ["javascript:123", "ftp://example.test", "https:///lecture", "https://bad host", "", "example.test:8443/bai-giang"],
    });

    expect(notes).toBe(
      content + "\n\n## Nguồn tham khảo\n\n- [\\[5\\] Video bài giảng](<https://example.test:8443/bai-giang>)\n",
    );
  });

  it("lists validated quiz reference links with their displayed timestamps", () => {
    const question = {
      question: "Mô hình nào phù hợp?", options: ["A", "B"], video_title: "Hồi quy",
      video_url: "https://youtu.be/quiz", timestamp: "01:15",
    };
    expect(buildStudyNotes("**Câu 1:** Mô hình nào phù hợp?", {
      ...response,
      type: "quiz",
      quizzes: [question, question, { ...question, video_url: "javascript:123" }],
    })).toContain("\n\n## Nguồn tham khảo\n\n- [Hồi quy · 01:15](<https://youtu.be/quiz>)\n");
  });
});

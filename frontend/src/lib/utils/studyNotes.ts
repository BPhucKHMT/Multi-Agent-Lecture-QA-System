import type { RagResponse } from "../../types/rag";
import { buildCitationItems } from "./citation";
import { normalizeSourceUrl } from "./sourceUrl";

function sourceLine(title: string, timestamp: string, url: string): string {
  const label = [title, timestamp].filter(Boolean).join(" · ")
    .replace(/\s+/g, " ")
    .replace(/[\\[\]`*_~!<>&|]/g, "\\$&");
  const destination = url.replace(/</g, "%3C").replace(/>/g, "%3E");
  return `- [${label}](<${destination}>)`;
}

export function buildStudyNotes(content: string, response: RagResponse): string {
  const sources = new Set<string>();
  for (const { marker, title, start_timestamp, video_url } of buildCitationItems(content, response)) {
    if (video_url) {
      sources.add(sourceLine(`${marker} ${title || "Video bài giảng"}`, start_timestamp, video_url));
    }
  }
  for (const question of response.quizzes ?? []) {
    const url = normalizeSourceUrl(question.video_url);
    if (url) {
      sources.add(sourceLine(question.video_title || "Xem bài giảng", question.timestamp, url));
    }
  }

  const sourceList = sources.size ? [...sources].join("\n") : "Không có nguồn bài giảng được liên kết.";
  return `${content}\n\n## Nguồn tham khảo\n\n${sourceList}\n`;
}

export function downloadStudyNotes(content: string, response: RagResponse): void {
  const file = new Blob([buildStudyNotes(content, response)], { type: "text/markdown;charset=utf-8" });
  const anchor = document.createElement("a");
  const url = URL.createObjectURL(file);
  anchor.href = url;
  anchor.download = "ghi-chu-puq.md";
  document.body.append(anchor);

  try {
    anchor.click();
  } finally {
    anchor.remove();
    // Cho trình duyệt thời gian đọc URL trước khi thu hồi.
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

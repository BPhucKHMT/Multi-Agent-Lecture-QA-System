import type { RagResponse } from "../../types/rag";
import { buildCitationItems } from "./citation";
import { closeUnfinishedFence } from "./markdown";

function sourceLine(title: string, timestamp: string, url: string): string {
  const label = [title, timestamp].filter(Boolean).join(" · ")
    .replace(/\s+/g, " ")
    .replace(/[\\[\]`*_~!<>&|]/g, "\\$&");
  const destination = url.replace(/</g, "%3C").replace(/>/g, "%3E");
  return `- [${label}](<${destination}>)`;
}

export function buildStudyNotes(content: string, response: RagResponse): string {
  if (response.type === "quiz") return content;

  const sources: string[] = [];
  for (const { marker, title, start_timestamp, video_url } of buildCitationItems(content, response)) {
    if (video_url) {
      sources.push(sourceLine(`${marker} ${title || "Video bài giảng"}`, start_timestamp, video_url));
    }
  }

  if (!sources.length) return content;
  return `${closeUnfinishedFence(content)}\n\n## Nguồn tham khảo\n\n${sources.join("\n")}\n`;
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

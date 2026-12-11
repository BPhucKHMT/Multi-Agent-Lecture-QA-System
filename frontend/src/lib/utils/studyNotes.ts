import type { RagResponse } from "../../types/rag";
import { buildCitationItems } from "./citation";
import { closeUnfinishedFence, findStudyNoteMarkers, isolateMathReferences } from "./markdown";

function markdownLabel(text: string): string {
  return text.replace(/\s+/g, " ").replace(/[\\[\]`*_~!<>&|#$]/g, "\\$&");
}

export function buildStudyNotes(content: string, response: RagResponse): string {
  if (response.type === "quiz") return content;

  const sections = [content];
  if (response.type === "math" && response.math_data) {
    const { goal, steps, verification } = response.math_data;
    const original = content.toLowerCase();
    let prefix = "puq-math-";
    while (original.includes(prefix)) prefix += "-";

    sections.push(`## Mục tiêu giải quyết\n\n${markdownLabel(goal)}`);
    for (const [index, step] of steps.entries()) {
      const title = step.title ? ` · ${markdownLabel(step.title)}` : "";
      sections.push(`### Bước ${index + 1}${title}\n\n${isolateMathReferences(step.content, `${prefix}${index + 1}`)}`);
    }
    const status = verification.status === "success" ? "Đã kiểm chứng bằng Sympy" : "Kiểm chứng chưa hoàn thiện";
    sections.push(`## ${status}\n\n${isolateMathReferences(verification.details, `${prefix}kiem-chung`)}`);
  }

  const sources: string[] = [];
  const markers = findStudyNoteMarkers(content);
  for (const { marker, title, start_timestamp, video_url } of buildCitationItems(markers.join(" "), response)) {
    if (video_url) {
      const label = [`${marker} ${title || "Video bài giảng"}`, start_timestamp].filter(Boolean).join(" · ");
      sources.push(`- [${markdownLabel(label)}](<${video_url}>)`);
    }
  }

  if (sources.length) sections.push(`## Nguồn tham khảo\n\n${sources.join("\n")}\n`);
  return sections.map((section, index) => index < sections.length - 1 ? closeUnfinishedFence(section) : section).join("\n\n");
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

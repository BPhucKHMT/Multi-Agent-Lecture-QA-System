import type { RagResponse } from "../../types/rag";
import { buildCitationItems } from "./citation";
import { closeUnfinishedFence, findStudyNoteMarkers, isolateMathReferences } from "./markdown";
import { normalizeSourceUrl } from "./sourceUrl";

function markdownLabel(text: string): string {
  return text.replace(/\s+/g, " ").replace(/[\\[\]`*_~!<>&|#$]/g, "\\$&");
}

function isSupportedStudyNoteSource(source: string): boolean {
  const url = source.trim();
  if (url.startsWith("//")) return Boolean(normalizeSourceUrl(`https:${url}`));

  const hasScheme = /^[a-z][a-z\d+.-]*:/i.test(url);
  const hasHostPort = /^(?:localhost|[\w-]+(?:\.[\w-]+)+):\d+(?:[/?#]|$)/i.test(url);
  return Boolean(normalizeSourceUrl(!hasScheme || hasHostPort ? `https://${url}` : url));
}

export function buildStudyNotes(content: string, response: RagResponse): string {
  if (response.type === "quiz") return content;

  const sections = [content];
  if (response.type === "math" && response.math_data) {
    const { goal, steps, verification } = response.math_data;
    const fields = isolateMathReferences(content, [...steps.map(step => step.content), verification.details]);

    const literalGoal = markdownLabel(goal.trim()).replace(/^(\d{1,9})?([-+.)])/, "$1\\$2");
    sections.push(`## Mục tiêu giải quyết\n\n${literalGoal}`);
    for (const [index, step] of steps.entries()) {
      const title = step.title ? ` · ${markdownLabel(step.title)}` : "";
      sections.push(`### Bước ${index + 1}${title}\n\n${fields[index]}`);
    }
    const status = verification.status === "success" ? "Đã kiểm chứng bằng Sympy" : "Kiểm chứng chưa hoàn thiện";
    sections.push(`## ${status}\n\n${fields[steps.length]}`);
  }

  const sources: string[] = [];
  const markers = findStudyNoteMarkers(content);
  for (const { index, marker, title, start_timestamp, video_url } of buildCitationItems(markers.join(" "), response)) {
    if (video_url && isSupportedStudyNoteSource(response.video_url[index])) {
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

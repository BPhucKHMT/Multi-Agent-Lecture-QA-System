import type { RagResponse } from "../../types/rag";
import { buildCitationItems } from "./citation";
import { closeUnfinishedBlock, findStudyNoteMarkers, isolateMathReferences } from "./markdown";
import { normalizeSourceUrl } from "./sourceUrl";

function markdownLabel(text: string): string {
  return text.replace(/\s+/g, " ").replace(/[\\[\]`*_~!<>&|#$]/g, "\\$&");
}

export function buildStudyNotes(content: string, response: RagResponse): string {
  if (response.type === "quiz") return content;

  const sections = [content];
  if (response.quiz_text) sections.push(response.quiz_text);
  if (response.type === "math" && response.math_data) {
    const { goal, steps, verification } = response.math_data;
    const fields = isolateMathReferences(content, [...steps.map(step => step.content), verification.details]);

    const literalGoal = markdownLabel(goal.trim()).replace(/^(\d{1,9})?([-+.)])/, "$1\\$2");
    sections.push(`## Problem Goal\n\n${literalGoal}`);
    for (const [index, step] of steps.entries()) {
      const title = step.title ? ` · ${markdownLabel(step.title)}` : "";
      sections.push(`### Step ${index + 1}${title}\n\n${fields[index]}`);
    }
    const status = verification.status === "success" ? "Verified with SymPy" : "Incomplete verification";
    sections.push(`## ${status}\n\n${fields[steps.length]}`);
  }

  const sources: string[] = [];
  const markers = findStudyNoteMarkers(content);
  for (const { index, marker, title, start_timestamp, video_url } of buildCitationItems(markers.join(" "), response)) {
    if (video_url && normalizeSourceUrl(response.video_url[index])) {
      const label = [`${marker} ${title || "Lecture video"}`, start_timestamp].filter(Boolean).join(" · ");
      const destination = video_url.replace(/&/g, "&amp;");
      sources.push(`- [${markdownLabel(label)}](<${destination}>)`);
    }
  }

  if (sources.length) sections.push(`## References\n\n${sources.join("\n")}\n`);
  return sections.map((section, index) => index < sections.length - 1 ? closeUnfinishedBlock(section) : section).join("\n\n");
}

export function downloadStudyNotes(content: string, response: RagResponse): void {
  const file = new Blob([buildStudyNotes(content, response)], { type: "text/markdown;charset=utf-8" });
  const anchor = document.createElement("a");
  const url = URL.createObjectURL(file);
  anchor.href = url;
  anchor.download = "puq-study-notes.md";
  document.body.append(anchor);

  try {
    anchor.click();
  } finally {
    anchor.remove();
    // Give the browser time to read the URL before revoking it.
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

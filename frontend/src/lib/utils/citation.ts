import type { Nodes } from "mdast";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkParse from "remark-parse";
import { unified } from "unified";
import { timestampToSeconds } from "./timestamp";

const citationMarkdown = unified().use(remarkParse).use(remarkGfm).use(remarkMath);
const CITATION_TOKENS = /\\[\\\[\]]|\[([0-9]+)\]/g;
type CitationMarker = { index: number; marker: string; offset: number };

export function findCitationMarkers(text: string): CitationMarker[] {
  const root = citationMarkdown.parse(text);
  const matches: CitationMarker[] = [];
  function visit(node: Nodes): void {
    if (node.type === "link" || node.type === "linkReference") return;
    if (node.type === "text") {
      const start = node.position?.start.offset;
      const end = node.position?.end.offset;
      if (start === undefined || end === undefined) return;
      for (const match of text.slice(start, end).matchAll(CITATION_TOKENS)) {
        if (match[1] !== undefined) {
          matches.push({ index: Number(match[1]), marker: match[0], offset: start + match.index });
        }
      }
    } else if ("children" in node) {
      node.children.forEach(visit);
    }
  }
  visit(root);
  return matches;
}

function uniqueCitationMarkers(text: string) {
  const seen = new Set<number>();
  return findCitationMarkers(text).filter(({ index }) => {
    if (seen.has(index)) return false;
    seen.add(index);
    return true;
  });
}

export function buildCitationItemsFromContext(text: string, docs: any[]): CitationItem[] {
  return uniqueCitationMarkers(text).map(({ index, marker }) => {
    const doc = docs[index];
    if (!doc) {
      return {
        index,
        marker,
        title: "Nguồn không xác định",
        filename: "",
        start_timestamp: "",
        end_timestamp: "",
        confidence: "low",
        video_url: "",
        warning: "out_of_range" as const,
      };
    }
    
    const rawVideoUrl = doc.video_url || "";
    const safeVideoUrl = sanitizeCitationUrl(rawVideoUrl);
    const startTimestamp = doc.start || doc.start_timestamp || "";
    const seconds = timestampToSeconds(startTimestamp);
    
    let finalUrl = safeVideoUrl;
    if (safeVideoUrl && seconds > 0) {
      try {
        const urlObj = new URL(safeVideoUrl);
        urlObj.searchParams.set("t", String(seconds));
        finalUrl = urlObj.toString();
      } catch (e) {
        console.error("Error building citation URL:", e);
      }
    }

    return {
      index,
      marker,
      title: doc.title || "Video bài giảng",
      filename: doc.filename || "",
      start_timestamp: startTimestamp,
      end_timestamp: doc.end || doc.end_timestamp || "",
      confidence: "medium",
      video_url: finalUrl,
      ...(!rawVideoUrl ? { warning: "missing_url" as const } : !safeVideoUrl ? { warning: "unsafe_url" as const } : {}),
    };
  });

}

type CitationMetadata = {
  video_url: string[];
  title: string[];
  filename: string[];
  start_timestamp: string[];
  end_timestamp: string[];
  confidence: string[];
};

export type CitationItem = {
  index: number;
  marker: string;
  title: string;
  filename: string;
  start_timestamp: string;
  end_timestamp: string;
  confidence: string;
  video_url: string;
  warning?: "out_of_range" | "missing_url" | "unsafe_url";
};

function sanitizeCitationUrl(videoUrl: string): string {
  if (!videoUrl) return "";
  let urlStr = videoUrl.trim();
  
  // Handle protocol-relative or missing protocol
  if (urlStr.startsWith("//")) {
    urlStr = "https:" + urlStr;
  } else if (!urlStr.match(/^[a-zA-Z]+:\/\//)) {
    urlStr = "https://" + urlStr;
  }

  try {
    const url = new URL(urlStr);
    // Basic YouTube domain validation if needed, but keep it generic for now
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      return "";
    }
    return url.toString();
  } catch {
    return "";
  }
}

export function normalizeSourceUrl(value: string): string | undefined {
  const url = value.replace(/^[\t-\r ]+|[\t-\r ]+$/g, "");
  if (!url) return "";
  if (!/^https?:\/\/[^/]/i.test(url)
    || /[\\\x00-\x20\x7f-\x9f\u00a0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f\u3000\ufeff]/.test(url)) return;
  return sanitizeCitationUrl(url) ? url : undefined;
}

export function buildCitationItems(text: string, metadata: CitationMetadata): CitationItem[] {
  return uniqueCitationMarkers(text).map(({ index, marker }) => {
    const rawVideoUrl = metadata.video_url[index] ?? "";
    if (index >= metadata.video_url.length) {
      return {
        index,
        marker,
        title: "",
        filename: "",
        start_timestamp: "",
        end_timestamp: "",
        confidence: "",
        video_url: "",
        warning: "out_of_range" as const,
      };
    }
    const safeVideoUrl = sanitizeCitationUrl(rawVideoUrl);
    const startTimestamp = metadata.start_timestamp[index] ?? "";
    const seconds = timestampToSeconds(startTimestamp);

    let finalUrl = safeVideoUrl;
    if (safeVideoUrl && seconds > 0) {
      try {
        const urlObj = new URL(safeVideoUrl);
        urlObj.searchParams.set("t", String(seconds));
        finalUrl = urlObj.toString();
      } catch (e) {
        console.error("Error building citation URL:", e);
      }
    }

    return {
      index,
      marker,
      title: metadata.title[index] ?? "Video bài giảng",
      filename: metadata.filename[index] ?? "",
      start_timestamp: startTimestamp,
      end_timestamp: metadata.end_timestamp[index] ?? "",
      confidence: metadata.confidence[index] ?? "",
      video_url: finalUrl,
      ...(!rawVideoUrl ? { warning: "missing_url" as const } : !safeVideoUrl ? { warning: "unsafe_url" as const } : {}),
    };
  });

}

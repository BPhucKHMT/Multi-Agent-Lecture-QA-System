import type { Link, Nodes, Paragraph, PhrasingContent, Root, Text } from "mdast";
import { decodeString } from "micromark-util-decode-string";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkParse from "remark-parse";
import { unified, type Processor } from "unified";
import { timestampToSeconds } from "./timestamp";

const citationMarkdown = unified().use(remarkParse).use(remarkCitationGfm).use(remarkMath);
const CITATION_TOKENS = /\\[\\\[\]]|\[([0-9]+)\]/g;
const DISPLAY_MARKER = /\[[0-9]+\]/g;
type CitationMarker = { index: number; marker: string; offset: number };
const autolinkFragments = new WeakMap<Text, { original: Text; start: number }>();

export function remarkCitationGfm(this: Processor): void {
  remarkGfm.call(this);
  const extensions = this.data("fromMarkdownExtensions");
  const gfm = extensions?.[extensions.length - 1];
  if (!Array.isArray(gfm)) return;
  const autolink = gfm.find((extension) => extension.enter?.literalAutolink);
  if (!autolink?.transforms) return;
  autolink.transforms = autolink.transforms.map((transform) => (tree) => {
    visitCitationText(tree, (node) => {
      const paragraph: Paragraph = { type: "paragraph", children: [node] };
      transform({ type: "root", children: [paragraph] });
      if (paragraph.children[0] === node) return;

      let start = 0;
      for (const child of paragraph.children) {
        if (child.type === "text") {
          autolinkFragments.set(child, { original: node, start });
          start += child.value.length;
        } else if (child.type === "link") {
          for (const label of child.children) {
            if (label.type === "text") start += label.value.length;
          }
        }
      }
      return paragraph.children;
    });
  });
}

function markersInText(node: Text, source: string): (CitationMarker & { displayOffset: number })[] {
  const fragment = autolinkFragments.get(node);
  const original = fragment?.original ?? node;
  const start = original.position?.start.offset;
  const end = original.position?.end.offset;
  if (start === undefined || end === undefined) return [];
  const display = original.value.matchAll(DISPLAY_MARKER);
  const fragmentStart = fragment?.start ?? 0;
  let sourceOffset = start;
  const markers = [];
  for (const raw of source.slice(start, end).matchAll(CITATION_TOKENS)) {
    if (raw[1] === undefined) continue;
    const offset = start + raw.index;
    for (const _ of decodeString(source.slice(sourceOffset, offset)).matchAll(DISPLAY_MARKER)) {
      display.next();
    }
    const match = display.next().value;
    if (match?.[0] !== raw[0]) return [];
    sourceOffset = offset + raw[0].length;
    const displayOffset = match.index - fragmentStart;
    if (displayOffset >= 0 && displayOffset + raw[0].length <= node.value.length) {
      markers.push({ index: Number(raw[1]), marker: raw[0], offset, displayOffset });
    }
  }
  return markers;
}

function visitCitationText(node: Nodes, visit: (node: Text) => PhrasingContent[] | void): void {
  if (node.type === "link" || node.type === "linkReference" || !("children" in node)) return;
  const children: Nodes[] = node.children;
  for (let i = 0; i < children.length; i++) {
    const child = children[i];
    if (child.type !== "text") {
      visitCitationText(child, visit);
      continue;
    }
    const replacement = visit(child);
    if (replacement) {
      children.splice(i, 1, ...replacement);
      i += replacement.length - 1;
    }
  }
}

export function findCitationMarkers(text: string): CitationMarker[] {
  const root = citationMarkdown.parse(text);
  const matches: CitationMarker[] = [];
  visitCitationText(root, (node) => {
    for (const { index, marker, offset } of markersInText(node, text)) {
      matches.push({ index, marker, offset });
    }
  });
  return matches;
}

export function linkCitationMarkers(citations: CitationItem[]) {
  const urls = new Map(citations.map(({ index, video_url }) => [index, video_url]));
  return (tree: Root, file: { value: string | Uint8Array }) => {
    if (!urls.size || typeof file.value !== "string") return;
    const source = file.value;
    visitCitationText(tree, (node) => {
      const parts: (Text | Link)[] = [];
      let end = 0;
      for (const { index, marker, displayOffset } of markersInText(node, source)) {
        const url = urls.get(index);
        if (!url) continue;
        parts.push({ type: "text", value: node.value.slice(end, displayOffset) });
        parts.push({ type: "link", url, children: [{ type: "text", value: `[${index}]` }] });
        end = displayOffset + marker.length;
      }
      if (parts.length) {
        parts.push({ type: "text", value: node.value.slice(end) });
        return parts;
      }
    });
  };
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

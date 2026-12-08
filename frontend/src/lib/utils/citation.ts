import type { Link, Nodes, Root, Text } from "mdast";
import { decodeString } from "micromark-util-decode-string";
import { timestampToSeconds } from "./timestamp";

const CITATION_TOKENS = /\\[\\\[\]]|\[([0-9]+)\]/g;
const DISPLAY_MARKER = /\[[0-9]+\]/g;

function markersInText(value: string, rawText: string) {
  const display = value.matchAll(DISPLAY_MARKER);
  const markers = [];
  let sourceOffset = 0;
  for (const raw of rawText.matchAll(CITATION_TOKENS)) {
    if (raw[1] === undefined) continue;
    for (const _ of decodeString(rawText.slice(sourceOffset, raw.index)).matchAll(DISPLAY_MARKER)) {
      display.next();
    }
    const match = display.next().value;
    if (match?.[0] !== raw[0]) return [];
    sourceOffset = raw.index + raw[0].length;
    markers.push({ index: Number(raw[1]), marker: raw[0], displayOffset: match.index });
  }
  return markers;
}

type CitationMarker = ReturnType<typeof markersInText>[number];

function visitCitationText(
  node: Nodes,
  source: string,
  visit: (node: Text, markers: CitationMarker[]) => (Text | Link)[] | void,
): void {
  if (node.type === "link" || node.type === "linkReference" || !("children" in node)) return;
  const children: Nodes[] = node.children;

  function replace(index: number, child: Text, markers: CitationMarker[]) {
    if (!markers.length) return;
    const replacement = visit(child, markers);
    if (replacement) children.splice(index, 1, ...replacement);
  }

  let nextOffset = node.position?.end.offset;
  for (let i = children.length - 1; i >= 0; i--) {
    const child = children[i];
    if (child.position) {
      const { start, end } = child.position;
      nextOffset = start.offset;
      if (child.type === "text" && start.offset !== undefined && end.offset !== undefined) {
        replace(i, child, markersInText(child.value, source.slice(start.offset, end.offset)));
      } else {
        visitCitationText(child, source, visit);
      }
      continue;
    }

    let first = i;
    while (first > 0 && !children[first - 1].position) first--;
    const startOffset = children[first - 1]?.position?.end.offset ?? node.position?.start.offset;
    if (startOffset !== undefined && nextOffset !== undefined) {
      const rawText = source.slice(startOffset, nextOffset);
      const fragments = children.slice(first, i + 1).map((fragment) => {
        if (fragment.type === "text") return fragment.value;
        if (fragment.type === "link" && fragment.children.length === 1 && fragment.children[0].type === "text") {
          return fragment.children[0].value;
        }
        return undefined;
      });
      const value = fragments.join("");
      if (fragments.every((fragment) => fragment !== undefined) && decodeString(rawText) === value) {
        const markers = markersInText(value, rawText);
        let end = value.length;
        for (let index = i; index >= first; index--) {
          const fragment = children[index];
          const start = end - (fragments[index - first]?.length ?? 0);
          if (fragment.type === "text") {
            replace(index, fragment, markers
              .filter(({ displayOffset, marker }) => displayOffset >= start && displayOffset + marker.length <= end)
              .map((marker) => ({ ...marker, displayOffset: marker.displayOffset - start })));
          }
          end = start;
        }
      }
    }
    i = first;
  }
}

export function linkCitationMarkers(citations: CitationItem[]) {
  const urls = new Map(citations.map(({ index, video_url }) => [index, video_url]));
  return (tree: Root, file: { value: string | Uint8Array }) => {
    if (!urls.size || typeof file.value !== "string") return;
    const source = file.value;
    visitCitationText(tree, source, (node, markers) => {
      const parts: (Text | Link)[] = [];
      let end = 0;
      for (const { index, marker, displayOffset } of markers) {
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
  const markers = new Map<number, string>();
  for (const [marker, digits] of text.matchAll(CITATION_TOKENS)) {
    if (digits === undefined) continue;
    const index = Number(digits);
    if (!markers.has(index)) markers.set(index, marker);
  }
  return Array.from(markers, ([index, marker]) => ({ index, marker }));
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

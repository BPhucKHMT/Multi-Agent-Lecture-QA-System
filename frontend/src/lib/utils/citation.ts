import { findCitationMarkers } from "./markdown";
import { normalizeSourceUrl } from "./sourceUrl";
import { timestampToSeconds } from "./timestamp";

type CitationInput = string | ReturnType<typeof findCitationMarkers>;

function uniqueCitationMarkers(input: CitationInput) {
  const seen = new Set<number>();
  const markers = typeof input === "string" ? findCitationMarkers(input) : input;
  return markers.filter(({ index }) => {
    if (seen.has(index)) return false;
    seen.add(index);
    return true;
  });
}

export function buildCitationItemsFromContext(input: CitationInput, docs: any[]): CitationItem[] {
  return uniqueCitationMarkers(input).map(({ index, marker }) => {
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
    const startTimestamp = doc.start || doc.start_timestamp || "";
    const safeVideoUrl = citationUrl(rawVideoUrl, startTimestamp);

    return {
      index,
      marker,
      title: doc.title || "Video bài giảng",
      filename: doc.filename || "",
      start_timestamp: startTimestamp,
      end_timestamp: doc.end || doc.end_timestamp || "",
      confidence: "medium",
      video_url: safeVideoUrl,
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

function citationUrl(videoUrl: string, startTimestamp: string): string {
  if (!videoUrl) return "";
  let url = videoUrl.trim();
  const hasScheme = /^[a-z][a-z\d+.-]*:/i.test(url);
  const hasLegacyHostPort = /^(?:localhost|[\w-]+(?:\.[\w-]+)+):\d+(?:[/?#]|$)/i.test(url);

  // Giữ liên kết cũ thiếu giao thức và kiểm tra giao thức được ghi rõ.
  if (url.startsWith("//")) {
    url = "https:" + url;
  } else if (!hasScheme || hasLegacyHostPort) {
    url = "https://" + url;
  }

  const safeUrl = normalizeSourceUrl(url);
  if (!safeUrl) return "";

  const video = new URL(safeUrl);
  const seconds = timestampToSeconds(startTimestamp);
  if (seconds !== undefined) video.searchParams.set("t", String(seconds));
  return video.href;
}

export function buildCitationItems(input: CitationInput, metadata: CitationMetadata): CitationItem[] {
  return uniqueCitationMarkers(input).map(({ index, marker }) => {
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
    const startTimestamp = metadata.start_timestamp[index] ?? "";
    const safeVideoUrl = citationUrl(rawVideoUrl, startTimestamp);

    return {
      index,
      marker,
      title: metadata.title[index] ?? "Video bài giảng",
      filename: metadata.filename[index] ?? "",
      start_timestamp: startTimestamp,
      end_timestamp: metadata.end_timestamp[index] ?? "",
      confidence: metadata.confidence[index] ?? "",
      video_url: safeVideoUrl,
      ...(!rawVideoUrl ? { warning: "missing_url" as const } : !safeVideoUrl ? { warning: "unsafe_url" as const } : {}),
    };
  });

}

import { findCitationMarkers } from "./markdown";
import { normalizeSourceUrl } from "./sourceUrl";
import { timestampToSeconds } from "./timestamp";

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
  return safeUrl ? new URL(safeUrl).href : "";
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

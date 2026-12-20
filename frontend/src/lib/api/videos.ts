import { ApiRequestError, apiClient } from "./client";
import type { VideoListResponse, VideoSummaryRequest, VideoSummaryResponse } from "../../types/api";

type GetVideosParams = {
  query?: string;
  page?: number;
  pageSize?: number;
};

export async function getVideos({ query = "", page = 1, pageSize = 20 }: GetVideosParams = {}): Promise<VideoListResponse> {
  const params = new URLSearchParams({
    query,
    page: String(page),
    page_size: String(pageSize),
  });
  return apiClient.get<VideoListResponse>(`/api/v1/videos?${params.toString()}`);
}

export async function summarizeVideo(payload: VideoSummaryRequest): Promise<VideoSummaryResponse> {
  const messages: Record<number, string> = {
    422: "Invalid video ID.",
    404: "Transcript not found for this video.",
    503: "Summary service is temporarily unavailable. Please try again.",
  };
  const fallback = "Unable to summarize the video.";
  const result = await apiClient
    .post<VideoSummaryResponse>("/api/v1/videos/summary", payload)
    .catch((error: unknown) => {
      throw new Error((error instanceof ApiRequestError && messages[error.status]) || fallback);
    });
  if (result?.video_id !== payload.video_id.trim() || typeof result.summary !== "string" || !result.summary.trim()) {
    throw new Error(fallback);
  }
  return result;
}

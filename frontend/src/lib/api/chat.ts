import { apiClient, authenticatedFetch, withTimeout } from "./client";
import type { ChatRequest, ChatStreamEvent } from "../../types/api";
import type { RagConfidence, RagResponse, RagResponseType } from "../../types/rag";

const VALID_TYPES: RagResponseType[] = ["rag", "direct", "quiz", "math", "coding", "error"];
const VALID_CONFIDENCE: RagConfidence[] = ["high", "medium", "low", "zero"];

function normalizeString(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function normalizeStringArray(value: unknown): string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string") ? value : [];
}

function normalizeConfidenceArray(value: unknown): RagConfidence[] {
  return Array.isArray(value) && value.every((item) => VALID_CONFIDENCE.includes(item as RagConfidence))
    ? (value as RagConfidence[])
    : [];
}

function normalizeType(value: unknown): RagResponseType {
  return VALID_TYPES.includes(value as RagResponseType) ? (value as RagResponseType) : "error";
}

export function normalizeRagResponse(response: Partial<RagResponse>): RagResponse {
  return {
    text: normalizeString(response.text),
    video_url: normalizeStringArray(response.video_url),
    title: normalizeStringArray(response.title),
    filename: normalizeStringArray(response.filename),
    start_timestamp: normalizeStringArray(response.start_timestamp),
    end_timestamp: normalizeStringArray(response.end_timestamp),
    confidence: normalizeConfidenceArray(response.confidence),
    type: normalizeType(response.type),
    quizzes: Array.isArray(response.quizzes) ? response.quizzes : undefined,
    math_data: response.math_data || undefined,
    coding_data: response.coding_data || undefined,
  };
}

export async function streamChat(
  payload: ChatRequest,
  onToken: (token: string) => void,
  onMetadata: (metadata: RagResponse, conversationId: string) => void,
  onContext: (docs: any[]) => void,
  onStatus: (status: string) => void,
  onError: (error: Error) => void,
  signal?: AbortSignal,
): Promise<void> {
  try {
    await withTimeout(async (timeoutSignal) => {
      const streamSignal = signal ? AbortSignal.any([signal, timeoutSignal]) : timeoutSignal;
      streamSignal.throwIfAborted();
      const response = await authenticatedFetch("/api/v1/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: streamSignal,
      });

      if (!response.ok) {
        await response.body?.cancel();
        throw new Error(`Streaming request failed: ${response.status}`);
      }

      const reader = response.body?.getReader();
      if (!reader) throw new Error("Không đọc được luồng chat.");

      const decoder = new TextDecoder();
      let buffer = "";
      let final: { response: RagResponse; conversationId: string } | undefined;
      const cancelReader = () => { void reader.cancel().catch(() => {}); };
      streamSignal.addEventListener("abort", cancelReader, { once: true });

      try {
        while (true) {
          streamSignal.throwIfAborted();
          const { done, value } = await reader.read();
          streamSignal.throwIfAborted();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() ?? "";

          for (const frame of frames) {
            streamSignal.throwIfAborted();
            const data = frame.split(/\r?\n/)
              .filter((line) => line.startsWith("data:"))
              .map((line) => line.slice(5).replace(/^ /, ""))
              .join("\n");
            if (!data) continue;

            if (data === "[DONE]" && final) {
              onMetadata(final.response, final.conversationId);
              return;
            }
            if (data === "[DONE]") {
              throw new Error("Luồng chat bị gián đoạn. Vui lòng thử lại.");
            }

            const event = JSON.parse(data) as ChatStreamEvent;
            if (event.type === "error") {
              throw new Error(event.content || "Lỗi xử lý luồng chat.");
            }
            if (event.type === "metadata") {
              const result = normalizeRagResponse(event.response ?? {});
              if (final || !event.conversation_id || result.type === "error" || !result.text.trim()) {
                throw new Error("Kết quả chat không hợp lệ. Vui lòng thử lại.");
              }
              final = { response: result, conversationId: event.conversation_id };
            } else if (event.type === "token") {
              onToken(event.content);
            } else if (event.type === "context") {
              onContext(event.docs);
            } else if (event.type === "status") {
              onStatus(event.status);
            }
          }
        }

        throw new Error("Luồng chat bị gián đoạn. Vui lòng thử lại.");
      } finally {
        streamSignal.removeEventListener("abort", cancelReader);
        cancelReader();
        reader.releaseLock();
      }
    });
  } catch (error) {
    if (!signal?.aborted) {
      onError(error instanceof Error ? error : new Error("Lỗi xử lý luồng chat."));
    }
  }
}

export async function fetchChatHistory(sessionId: string): Promise<any[]> {
  const query = new URLSearchParams({ session_id: sessionId });
  return apiClient.get<any[]>(`/api/v1/chat/history?${query}`);
}

export async function fetchChatSessions(): Promise<any[]> {
  return apiClient.get<any[]>("/api/v1/chat/sessions");
}


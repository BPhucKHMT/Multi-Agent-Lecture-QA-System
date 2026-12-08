import { apiClient, authenticatedFetch } from "./client";
import { normalizeSourceUrl } from "../utils/citation";
import { normalizeDisplayText, stripDirectionalOverrides, visibleText } from "../utils/visibleText";
import type { ChatRequest, ChatStreamEvent } from "../../types/api";
import type { MathData, QuizQuestion, RagConfidence, RagResponse, RagResponseType } from "../../types/rag";

const VALID_TYPES: RagResponseType[] = ["rag", "direct", "quiz", "math", "coding", "error"];
const VALID_CONFIDENCE: RagConfidence[] = ["high", "medium", "low", "zero"];
const CITATION_FIELDS = ["video_url", "title", "filename", "start_timestamp", "end_timestamp", "confidence"] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function normalizeString(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function isNonblank(value: unknown): value is string {
  return typeof value === "string" && Boolean(visibleText(value));
}

function isConfidence(value: unknown): value is RagConfidence {
  return VALID_CONFIDENCE.includes(value as RagConfidence);
}

function isMathData(value: unknown): value is MathData {
  return isRecord(value)
    && isNonblank(value.goal)
    && Array.isArray(value.steps)
    && value.steps.length > 0
    && value.steps.every((step) =>
      isRecord(step) && typeof step.title === "string" && isNonblank(step.content)
    )
    && isRecord(value.verification)
    && ["success", "warning", "error"].includes(value.verification.status as string)
    && typeof value.verification.details === "string";
}

function normalizeQuizQuestion(value: unknown): QuizQuestion | undefined {
  if (!isRecord(value) || typeof value.question !== "string" || !isStringArray(value.options)) return;
  if (!visibleText(value.question)) return;
  const { question_type: kind, correct_answer: inputAnswer, video_url = "", timestamp = "", explanation, video_title } = value;
  if (kind !== undefined && !["multiple_choice", "true_false", "short_answer"].includes(kind as string)) return;
  const visibleOptions = value.options.map(visibleText);
  if (kind !== "short_answer" && (!visibleOptions.length || !visibleOptions.every(Boolean)
    || new Set(visibleOptions).size !== visibleOptions.length)) return;
  if (typeof video_url !== "string" || typeof timestamp !== "string") return;
  const url = normalizeSourceUrl(video_url);
  const time = timestamp.replace(/^[\t-\r ]+|[\t-\r ]+$/g, "");
  if (url === undefined) return;
  if (time && !/^(?:[0-9]+:[0-5]?[0-9]|[0-9]+):[0-5]?[0-9]$/.test(time)) return;
  if ((explanation !== undefined && typeof explanation !== "string")
    || (video_title !== undefined && typeof video_title !== "string")) return;

  const normalized = {
    ...value, question: normalizeDisplayText(value.question), options: value.options.map(normalizeDisplayText),
    video_url: url, timestamp: time,
    ...(explanation === undefined ? {} : { explanation: stripDirectionalOverrides(explanation) }),
    ...(video_title === undefined ? {} : { video_title: stripDirectionalOverrides(video_title) }),
  };
  if (inputAnswer === undefined) return normalized;
  if (typeof inputAnswer !== "string") return;
  const answer = visibleText(inputAnswer);
  if (answer && (kind === "short_answer" || visibleOptions.includes(answer))) {
    return { ...normalized, correct_answer: normalizeDisplayText(inputAnswer) };
  }
}

function normalizeType(value: unknown): RagResponseType {
  return VALID_TYPES.includes(value as RagResponseType) ? (value as RagResponseType) : "error";
}

export function normalizeRagResponse(value: unknown): RagResponse {
  const response = isRecord(value) ? value : {};
  const urls = Array.isArray(response.video_url) ? response.video_url : [];
  const citationStrings = (values: unknown) =>
    urls.map((_, index) => normalizeString(Array.isArray(values) ? values[index] : undefined));
  const confidence: unknown[] = Array.isArray(response.confidence) ? response.confidence : [];
  const quizzes = Array.isArray(response.quizzes) ? response.quizzes.map(normalizeQuizQuestion) : [];
  return {
    text: normalizeString(response.text),
    video_url: urls.map(normalizeString),
    title: citationStrings(response.title),
    filename: citationStrings(response.filename),
    start_timestamp: citationStrings(response.start_timestamp),
    end_timestamp: citationStrings(response.end_timestamp),
    confidence: urls.map((_, index) => isConfidence(confidence[index]) ? confidence[index] : "low"),
    type: normalizeType(response.type),
    quizzes: quizzes.length > 0 && quizzes.every((question) => question !== undefined) ? quizzes : undefined,
    math_data: isMathData(response.math_data) ? response.math_data : undefined,
    coding_data: response.coding_data || undefined,
  };
}

function finalChatResponse(value: unknown): RagResponse | undefined {
  if (!isRecord(value)) return;
  const response = normalizeRagResponse(value);
  if (response.type === "error" || !isNonblank(response.text)
    || (response.type === "math" && !response.math_data)
    || (response.type === "quiz" && !response.quizzes)) return;

  const hasAlignedCitations = CITATION_FIELDS.every((key) => {
    const field = value[key];
    if (field === undefined) return response.video_url.length === 0;
    return isStringArray(field) && field.length === response.video_url.length
      && (key !== "confidence" || field.every(isConfidence));
  });
  if (!hasAlignedCitations) return;
  if (response.type === "rag" && response.video_url.some((url) => url !== "" && !normalizeSourceUrl(url))) return;
  return response;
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
    signal?.throwIfAborted();
    const response = await authenticatedFetch("/api/v1/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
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
    signal?.addEventListener("abort", cancelReader, { once: true });

    try {
      while (true) {
        signal?.throwIfAborted();
        const { done, value } = await reader.read();
        signal?.throwIfAborted();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() ?? "";

        for (const frame of frames) {
          signal?.throwIfAborted();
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
            const result = finalChatResponse(event.response);
            if (final || typeof event.conversation_id !== "string" || !event.conversation_id || !result) {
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
      signal?.removeEventListener("abort", cancelReader);
      cancelReader();
      reader.releaseLock();
    }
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


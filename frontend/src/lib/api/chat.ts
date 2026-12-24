import { ApiRequestError, apiClient, authenticatedFetch } from "./client";
import { normalizeSourceUrl } from "../utils/sourceUrl";
import { hasVisibleText, stripDirectionalOverrides } from "../utils/visibleText";
import type { AnswerFeedback, AnswerFeedbackRating, ChatRequest, ChatStreamEvent } from "../../types/api";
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
  return typeof value === "string" && hasVisibleText(value);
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
  if (!isRecord(value) || !isNonblank(value.question) || !isStringArray(value.options)
    || !value.options.every(hasVisibleText)) return;
  const { question_type: kind, correct_answer: inputAnswer, video_url = "", timestamp = "", explanation, video_title } = value;
  if (kind !== undefined && !["multiple_choice", "true_false", "short_answer"].includes(kind as string)) return;
  if (kind !== "short_answer" && !value.options.length) return;
  if (typeof video_url !== "string" || typeof timestamp !== "string") return;
  const url = normalizeSourceUrl(video_url);
  const time = timestamp.replace(/^[\t-\r ]+|[\t-\r ]+$/g, "");
  if (url === undefined) return;
  if (time && !/^(?:[0-9]+:[0-5]?[0-9]|[0-9]+):[0-5]?[0-9]$/.test(time)) return;
  if ((explanation !== undefined && typeof explanation !== "string")
    || (video_title !== undefined && typeof video_title !== "string")) return;
  if (inputAnswer !== undefined && !isNonblank(inputAnswer)) return;

  return {
    ...value, question: stripDirectionalOverrides(value.question), options: value.options,
    video_url: url, timestamp: time,
    ...(explanation === undefined ? {} : { explanation: hasVisibleText(explanation) ? stripDirectionalOverrides(explanation) : "" }),
    ...(video_title === undefined ? {} : { video_title: hasVisibleText(video_title) ? stripDirectionalOverrides(video_title) : "" }),
  };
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

export function normalizeAnswerFeedback(value: unknown): AnswerFeedback | null {
  if (!isRecord(value)) return null;
  if (value.rating !== "up" && value.rating !== "down") return null;
  return {
    rating: value.rating,
    reason: typeof value.reason === "string" && value.reason.trim() ? value.reason : null,
    updated_at: typeof value.updated_at === "string" ? value.updated_at : null,
  };
}

export type ChatStreamMetadataMeta = {
  messageId?: string;
  feedback?: AnswerFeedback | null;
};

export async function streamChat(
  payload: ChatRequest,
  onToken: (token: string) => void,
  onMetadata: (metadata: RagResponse, conversationId: string, meta?: ChatStreamMetadataMeta) => void,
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
    if (!reader) throw new Error("Unable to read chat stream.");

    const decoder = new TextDecoder();
    let buffer = "";
    let final: { response: RagResponse; conversationId: string; meta?: ChatStreamMetadataMeta } | undefined;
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
            if (final.meta !== undefined) {
              onMetadata(final.response, final.conversationId, final.meta);
            } else {
              onMetadata(final.response, final.conversationId);
            }
            return;
          }
          if (data === "[DONE]") {
            throw new Error("Chat stream was interrupted. Please try again.");
          }

          const event = JSON.parse(data) as ChatStreamEvent;
          if (event.type === "error") {
            throw new Error(event.content || "Error processing chat stream.");
          }
          if (event.type === "metadata") {
            const result = finalChatResponse(event.response);
            if (final || typeof event.conversation_id !== "string" || !event.conversation_id || !result) {
              throw new Error("Invalid chat response. Please try again.");
            }
            const hasMeta = event.message_id !== undefined || event.feedback !== undefined;
            const meta: ChatStreamMetadataMeta | undefined = hasMeta
              ? {
                messageId: typeof event.message_id === "string" && event.message_id ? event.message_id : undefined,
                feedback: normalizeAnswerFeedback(event.feedback),
              }
              : undefined;
            final = { response: result, conversationId: event.conversation_id, meta };
          } else if (event.type === "token") {
            onToken(event.content);
          } else if (event.type === "context") {
            onContext(event.docs);
          } else if (event.type === "status") {
            onStatus(event.status);
          }
        }
      }

      throw new Error("Chat stream was interrupted. Please try again.");
    } finally {
      signal?.removeEventListener("abort", cancelReader);
      cancelReader();
      reader.releaseLock();
    }
  } catch (error) {
    if (!signal?.aborted) {
      onError(error instanceof Error ? error : new Error("Error processing chat stream."));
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

export async function saveAnswerFeedback(
  messageId: string,
  rating: AnswerFeedbackRating,
  reason?: string | null,
): Promise<AnswerFeedback> {
  const payload = rating === "down" && reason && reason.trim()
    ? { rating, reason: reason.trim() }
    : { rating };
  const result = await apiClient.put<AnswerFeedback>(
    `/api/v1/chat/messages/${encodeURIComponent(messageId)}/feedback`,
    payload,
  );
  return normalizeAnswerFeedback(result) ?? { rating, reason: rating === "down" ? reason?.trim() || null : null };
}

export async function deleteAnswerFeedback(messageId: string): Promise<void> {
  await apiClient.delete(`/api/v1/chat/messages/${encodeURIComponent(messageId)}/feedback`);
}

export async function deleteChatSession(sessionId: string, signal?: AbortSignal): Promise<void> {
  try {
    await apiClient.delete(`/api/v1/chat/sessions/${encodeURIComponent(sessionId)}`, signal);
  } catch (error) {
    // The list may still contain a conversation deleted in another tab.
    if (!(error instanceof ApiRequestError && error.status === 404)) throw error;
  }
}


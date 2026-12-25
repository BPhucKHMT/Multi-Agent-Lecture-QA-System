import { BookOpen, Download, LoaderCircle, MessagesSquare } from "lucide-react";
import AnswerFeedbackControls from "./AnswerFeedbackControls";
import MarkdownRenderer from "./MarkdownRenderer";
import CitationList from "./CitationList";
import QuizComponent from "./QuizComponent";
import MathComponent from "./MathComponent";
import { downloadStudyNotes } from "../../lib/utils/studyNotes";
import { hasVisibleText } from "../../lib/utils/visibleText";
import type { AnswerFeedbackRating } from "../../types/api";
import type { ConversationMessage } from "../../store/conversationStore";

type MessageListProps = {
  messages: ConversationMessage[];
  isLoading?: boolean;
  streamingStatus?: string | null;
  onFeedbackSave?: (messageId: string, rating: AnswerFeedbackRating) => Promise<void>;
  onFeedbackRemove?: (messageId: string) => Promise<void>;
};

function MessageLoading({ status, compact = false }: { status: string; compact?: boolean }) {
  return (
    <div className="space-y-3">
      <p className={`flex items-center gap-2 text-sm text-slate-700 ${compact ? "leading-7" : ""}`}>
        <LoaderCircle aria-hidden="true" className="h-4 w-4 shrink-0 text-teal-800 motion-safe:animate-spin" />
        {status}
      </p>
      {!compact && (
        <div aria-hidden="true" className="max-w-sm space-y-2">
          <div className="puq-skeleton h-2 w-full" />
          <div className="puq-skeleton h-2 w-2/3" />
        </div>
      )}
    </div>
  );
}

export default function MessageList({
  messages,
  isLoading = false,
  streamingStatus,
  onFeedbackSave,
  onFeedbackRemove,
}: MessageListProps) {
  if (messages.length === 0) {
    if (isLoading) {
      return <MessageLoading status={streamingStatus || "Loading conversation…"} />;
    }

    return (
      <div className="mx-auto max-w-sm py-10 text-center sm:py-16">
        <MessagesSquare aria-hidden="true" className="mx-auto mb-4 h-7 w-7 text-teal-800" />
        <h2 className="text-xl font-bold tracking-tight">Start a conversation</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Ask a question about a lecture to get answers with video citations.
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-7 pb-2 sm:gap-9">
      {messages.map((message, index) => {
        if (message.role === "user") {
          return (
            <div key={message.id} className="max-w-[90%] self-end rounded-xl bg-slate-100 px-4 py-3 sm:max-w-[75%]">
              <span className="sr-only">You</span>
              <p className="whitespace-pre-wrap leading-relaxed [overflow-wrap:anywhere]">{message.content}</p>
            </div>
          );
        }

        const hasText = hasVisibleText(message.content);
        const isWaiting = index === messages.length - 1 && isLoading && !hasText && !message.response;
        if (!hasText && !message.response && !isWaiting) return null;
        const isStreaming = message.isStreaming === true;

        const notesResponse = isStreaming || !hasText || message.response?.type === "error"
          ? undefined
          : message.response;

        return (
          <div key={message.id} className="min-w-0 space-y-3">
            <p className="flex items-center gap-2 text-sm font-bold">
              <BookOpen aria-hidden="true" className="h-4 w-4 text-teal-800" />
              <span className="relative">
                PUQ Chatbot
                {isStreaming && !isWaiting && (
                  <span className="puq-cursor absolute left-full top-0.5" aria-hidden="true" />
                )}
              </span>
            </p>

            {isWaiting ? (
              <MessageLoading status={streamingStatus || "Generating response…"} compact />
            ) : (
              <>
                {message.response?.type === "quiz" && message.response.quizzes ? (
                  <QuizComponent questions={message.response.quizzes} />
                ) : message.response?.type === "math" && message.response.math_data ? (
                  <MathComponent data={message.response.math_data} />
                ) : (
                  <MarkdownRenderer
                    content={message.content}
                    response={message.response}
                    tempContext={message.tempContext}
                    isStreaming={isStreaming}
                  />
                )}
                {message.response?.type === "rag" && message.response.quizzes && (
                  <QuizComponent questions={message.response.quizzes} />
                )}
                {message.response && <CitationList response={message.response} />}
                {notesResponse && (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      className="puq-button touch-manipulation"
                      onClick={() => downloadStudyNotes(message.content, notesResponse)}
                    >
                      <Download aria-hidden="true" className="h-4 w-4 shrink-0" />
                      Download notes
                    </button>
                    {message.messageId && onFeedbackSave && onFeedbackRemove && (
                      <AnswerFeedbackControls
                        messageId={message.messageId}
                        feedback={message.feedback}
                        onSave={onFeedbackSave}
                        onRemove={onFeedbackRemove}
                      />
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}

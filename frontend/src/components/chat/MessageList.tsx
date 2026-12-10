import { User, Sparkles } from "lucide-react";
import { motion, AnimatePresence, useReducedMotion } from "framer-motion";
import MarkdownRenderer from "./MarkdownRenderer";
import CitationList from "./CitationList";
import QuizComponent from "./QuizComponent";
import MathComponent from "./MathComponent";
import type { ConversationMessage } from "../../store/conversationStore";

type MessageListProps = {
  messages: ConversationMessage[];
  isLoading?: boolean;
  streamingStatus?: string | null;
};

export function getMessageAnimationDelay(): string {
  return "0ms";
}

export default function MessageList({ messages, isLoading = false, streamingStatus = null }: MessageListProps) {
  const reducedMotion = useReducedMotion();

  if (messages.length === 0 && !isLoading) {
    return (
      <div className="flex h-full flex-col items-center justify-center py-12 text-slate-400">
        <div className="mb-6 flex h-16 w-16 items-center justify-center rounded-3xl bg-slate-100 text-slate-400 border border-slate-200/40 shadow-sm">
          <Sparkles className="h-8 w-8 text-teal-600" strokeWidth={1.5} />
        </div>
        <h3 className="text-[17px] font-bold text-slate-950">Bắt đầu trò chuyện</h3>
        <p className="mt-2 max-w-[280px] text-center text-[14.5px] leading-relaxed opacity-70">
          Hãy đặt một câu hỏi để AI phân tích và tìm trích dẫn từ video học tập của bạn.
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6 pb-4">
      <AnimatePresence initial={false}>
        {messages.map((message, index) => {
          const isUser = message.role === "user";
          const isLatestAssistant = !isUser && index === messages.length - 1;
          const hasText = message.content.trim() !== "";
          const isAssistantWaiting = isLatestAssistant && isLoading && !hasText && !message.response;
          const showAssistantBubble = isUser || hasText || message.response || isAssistantWaiting;

          if (!showAssistantBubble) return null;

          const isStreaming = !isUser && message.isStreaming === true;

          return (
            <motion.div
              key={message.id}
              initial={reducedMotion ? false : { opacity: 0, y: 15, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={reducedMotion ? undefined : { opacity: 0, y: -10 }}
              transition={{ type: "spring", stiffness: 400, damping: 28 }}
              className={`flex w-full min-w-0 gap-4 ${isUser ? "flex-row-reverse" : "flex-row"}`}
            >
              <div className={`mt-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl shadow-sm border transition-all duration-300 ${
                isUser ? "bg-slate-900 text-white border-slate-950" : "bg-white text-teal-600 border-slate-200/60"
              }`}>
                {isUser ? <User className="h-4 w-4" /> : <Sparkles className="h-4 w-4" />}
              </div>

              <div className={`group relative min-w-0 min-h-[44px] max-w-[85%] sm:max-w-[75%] px-6 py-3 transition-colors motion-reduce:transition-none flex items-center overflow-hidden ${
                isUser
                  ? "w-fit rounded-[1.75rem] rounded-tr-none bg-slate-900 text-white shadow-md shadow-slate-900/5 border border-slate-950"
                  : `w-full rounded-[1.75rem] rounded-tl-none border ${
                      isStreaming
                        ? "border-teal-300 bg-white"
                        : "border-slate-200/80 bg-white/80"
                    } text-slate-800 shadow-[0_2px_8px_rgba(15,23,42,0.03)] backdrop-blur-md hover:border-slate-300/80 hover:bg-white hover:shadow-[0_8px_24px_rgba(15,23,42,0.06)]`
              }`}>
                {isStreaming && (
                  <span className="puq-cursor absolute bottom-3 right-3" aria-hidden="true" />
                )}

                {isUser ? (
                  <p className="whitespace-pre-wrap [overflow-wrap:anywhere] text-[15px] font-medium leading-relaxed tracking-tight">{message.content}</p>
                ) : (
                  <div className="flex w-full min-w-0 flex-col gap-3">
                    {isAssistantWaiting ? (
                      <p className="text-sm leading-7 text-teal-800">
                        {streamingStatus || "Đang tạo câu trả lời..."}
                      </p>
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
                        {message.response && <CitationList response={message.response} />}
                      </>
                    )}
                  </div>
                )}
              </div>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}

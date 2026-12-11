import { useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { CheckCircle2, XCircle, Info, ExternalLink, RotateCcw } from "lucide-react";
import type { QuizQuestion } from "../../types/rag";
import { stripDirectionalOverrides } from "../../lib/utils/visibleText";
import { getQuizProgress, retryMissedAnswers } from "./quizProgress";

interface QuizComponentProps {
  questions: QuizQuestion[];
}

const answerFocusClass = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700";

function getAnswerFeedback(question: QuizQuestion, selectedAnswer?: string) {
  if (question.question_type === "short_answer") {
    return "Đã ghi nhận câu trả lời. Câu trả lời ngắn không được tự chấm.";
  }
  if (!question.correct_answer) return "Đã ghi nhận lựa chọn.";
  return selectedAnswer === question.correct_answer
    ? "Chính xác!"
    : `Chưa đúng. Đáp án là: ${stripDirectionalOverrides(question.correct_answer)}`;
}

export default function QuizComponent({ questions }: QuizComponentProps) {
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const [revealedAnswers, setRevealedAnswers] = useState<Record<number, boolean>>({});
  const [lastSubmittedIndex, setLastSubmittedIndex] = useState<number | null>(null);
  const [retryQuestionIndexes, setRetryQuestionIndexes] = useState<number[]>([]);
  const firstMissedQuestionRef = useRef<HTMLHeadingElement>(null);

  const { gradableCount, isCompleted, missedQuestionIndexes, score } = getQuizProgress(
    questions, answers, revealedAnswers,
  );
  const canRetryMissed = isCompleted && missedQuestionIndexes.length > 0;

  const handleSelect = (qIndex: number, option: string) => {
    if (answers[qIndex]) return;
    setAnswers({ ...answers, [qIndex]: option });
    setLastSubmittedIndex(qIndex);
  };

  const handleShortAnswerChange = (qIndex: number, value: string) => {
    setAnswers({ ...answers, [qIndex]: value });
  };

  const handleRevealAnswer = (qIndex: number) => {
    if (revealedAnswers[qIndex] || !answers[qIndex]?.trim()) return;
    setRevealedAnswers({ ...revealedAnswers, [qIndex]: true });
    setLastSubmittedIndex(qIndex);
  };

  const handleReset = () => {
    setAnswers({});
    setRevealedAnswers({});
    setLastSubmittedIndex(null);
    setRetryQuestionIndexes([]);
  };

  const handleRetryMissed = () => {
    firstMissedQuestionRef.current?.focus();
    setAnswers(retryMissedAnswers(answers, missedQuestionIndexes));
    setRetryQuestionIndexes(missedQuestionIndexes);
    setLastSubmittedIndex(null);
  };

  const completionSummary = gradableCount
    ? `Chính xác ${score}/${gradableCount} câu trắc nghiệm`
    : "Đã hoàn thành bộ câu hỏi";
  const lastSubmittedQuestion = lastSubmittedIndex === null ? undefined : questions[lastSubmittedIndex];
  const announcement = lastSubmittedQuestion && lastSubmittedIndex !== null
    ? `Câu ${lastSubmittedIndex + 1}. ${getAnswerFeedback(lastSubmittedQuestion, answers[lastSubmittedIndex])}`
    : retryQuestionIndexes.length > 0
      ? `Đã mở lại ${retryQuestionIndexes.length} câu sai.`
      : "";

  return (
    <div className="flex flex-col gap-6 py-2">
      <div role="status" aria-atomic="true" className="sr-only">
        {announcement && (isCompleted ? `${announcement} ${completionSummary}.` : announcement)}
      </div>
      <div className="flex items-center justify-between border-b border-slate-200/60 pb-4">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-50 border border-teal-100 text-teal-600">
            <span className="text-sm font-bold">Q</span>
          </div>
          <h3 className="text-[16px] font-bold text-slate-900">Bài kiểm tra kiến thức nhanh</h3>
        </div>
        {(Object.keys(answers).length > 0 || retryQuestionIndexes.length > 0) && (
          <button
            onClick={handleReset}
            className="flex items-center gap-1.5 text-xs font-semibold text-slate-400 transition hover:text-teal-600"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Làm lại
          </button>
        )}
      </div>

      <div className="space-y-8">
        {questions.map((q, qIndex) => {
          const questionType = q.question_type ?? "multiple_choice";
          const hasAnswer = Boolean(q.correct_answer);
          const displayAnswer = stripDirectionalOverrides(q.correct_answer ?? "");
          const selectedAnswer = answers[qIndex];
          const isCorrect = hasAnswer && selectedAnswer === q.correct_answer;
          const isRevealed = questionType === "short_answer"
            ? Boolean(revealedAnswers[qIndex])
            : Boolean(selectedAnswer);
          const isWaitingForRetry = !isRevealed && retryQuestionIndexes.includes(qIndex);
          const sourceLink = q.video_url && (
            <a
              href={q.video_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg bg-white/60 px-2.5 py-1 text-[11px] font-bold text-slate-700 shadow-sm transition hover:bg-white hover:text-teal-600"
            >
              <ExternalLink className="h-3 w-3 text-teal-600" />
              {q.video_title || "Xem bài giảng"}{q.timestamp && ` tại ${q.timestamp}`}
            </a>
          );

          return (
            <div key={qIndex} className="group relative">
              <div className="mb-4 flex items-start gap-3">
                <span aria-hidden="true" className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[11px] font-bold text-slate-600">
                  {qIndex + 1}
                </span>
                <h4
                  ref={canRetryMissed && qIndex === missedQuestionIndexes[0] ? firstMissedQuestionRef : undefined}
                  tabIndex={-1}
                  className={`rounded-sm text-[17px] font-extrabold text-slate-900 leading-snug tracking-tight ${answerFocusClass}`}
                >
                  <span className="sr-only">Câu {qIndex + 1}. </span>{q.question}
                </h4>
              </div>

              {questionType === "short_answer" ? (
                <div className="space-y-3">
                  <textarea
                    aria-label={`Câu trả lời cho câu ${qIndex + 1}`}
                    value={selectedAnswer ?? ""}
                    onChange={(event) => handleShortAnswerChange(qIndex, event.target.value)}
                    rows={3}
                    className="w-full resize-y rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-sm leading-relaxed text-slate-800 outline-none transition focus:border-teal-400 focus:ring-2 focus:ring-teal-100"
                    placeholder="Nhập câu trả lời của bạn..."
                  />
                  <button
                    type="button"
                    disabled={!isRevealed && !selectedAnswer?.trim()}
                    aria-disabled={isRevealed || undefined}
                    tabIndex={isRevealed ? -1 : undefined}
                    onClick={() => handleRevealAnswer(qIndex)}
                    className={`min-h-10 rounded-lg px-4 py-2 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-50 ${answerFocusClass} ${
                      isRevealed
                        ? "cursor-not-allowed bg-slate-100 text-slate-700"
                        : "bg-teal-700 text-white hover:bg-teal-800"
                    }`}
                  >
                    {q.correct_answer ? "Xem đáp án tham khảo" : "Ghi nhận câu trả lời"}
                  </button>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {(q.options ?? []).map((option, oIndex) => {
                    const isOptionSelected = selectedAnswer === option;
                    const isOptionCorrect = hasAnswer && option === q.correct_answer;
                    let stateStyle = "border-slate-200 bg-white hover:border-teal-300 hover:bg-teal-50/30";
                    if (selectedAnswer) {
                      if (isOptionCorrect) {
                        stateStyle = "border-emerald-300 bg-emerald-50 text-emerald-900 ring-1 ring-emerald-300";
                      } else if (isOptionSelected && hasAnswer) {
                        stateStyle = "border-rose-300 bg-rose-50 text-rose-900 ring-1 ring-rose-300";
                      } else if (isOptionSelected) {
                        stateStyle = "border-blue-300 bg-blue-50 text-blue-900 ring-1 ring-blue-300";
                      } else {
                        stateStyle = "border-slate-200 bg-slate-50/50 text-slate-600 opacity-75";
                      }
                    }

                    return (
                      <button
                        key={oIndex}
                        type="button"
                        disabled={isRevealed && !isOptionSelected}
                        aria-disabled={isRevealed && isOptionSelected || undefined}
                        tabIndex={isRevealed ? -1 : undefined}
                        onClick={() => handleSelect(qIndex, option)}
                        className={`relative flex min-h-11 items-center gap-3 rounded-xl border px-3.5 py-3 text-left text-[14.5px] font-medium transition-all duration-200 ${answerFocusClass} ${stateStyle} ${
                          !selectedAnswer ? "active:scale-[0.98]" : ""
                        }`}
                      >
                        <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-slate-50 text-[10px]">
                          {hasAnswer && selectedAnswer && isOptionCorrect ? <CheckCircle2 className="h-3.5 w-3.5" /> :
                           hasAnswer && selectedAnswer && isOptionSelected ? <XCircle className="h-3.5 w-3.5" /> :
                           String.fromCharCode(65 + oIndex)}
                        </div>
                        <span className="flex-1 leading-snug">{stripDirectionalOverrides(option)}</span>
                      </button>
                    );
                  })}
                </div>
              )}

              {isWaitingForRetry && sourceLink && <div className="mt-3">{sourceLink}</div>}
              <AnimatePresence key={isWaitingForRetry ? "retry" : "feedback"}>
                {isRevealed && (
                  <motion.div
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: "auto" }}
                    exit={{ opacity: 0, height: 0 }}
                    className="overflow-hidden"
                  >
                    <div className={`mt-3 rounded-xl border p-3.5 ${
                      hasAnswer && questionType !== "short_answer"
                        ? isCorrect ? "border-emerald-100 bg-emerald-50/30" : "border-blue-100 bg-blue-50/30"
                        : "border-blue-100 bg-blue-50/30"
                    }`}>
                      <div className="flex items-start gap-2.5">
                        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600" />
                        <div className="space-y-1.5">
                          {questionType === "short_answer" ? (
                            <>
                              <p className="text-[12.5px] font-bold text-blue-800">
                                {getAnswerFeedback(q, selectedAnswer)}
                              </p>
                              {q.correct_answer && (
                                <p className="text-[13px] leading-relaxed text-slate-700">
                                  Đáp án tham khảo: {displayAnswer}
                                </p>
                              )}
                            </>
                          ) : (
                            <p className={`text-[12.5px] font-bold ${
                              hasAnswer && isCorrect ? "text-emerald-800" : "text-blue-800"
                            }`}>
                              {getAnswerFeedback(q, selectedAnswer)}
                            </p>
                          )}
                          {q.explanation && (
                            <p className="text-[13px] leading-relaxed text-slate-600">{q.explanation}</p>
                          )}
                          {sourceLink}
                        </div>
                      </div>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              {qIndex < questions.length - 1 && (
                <div className="mt-8 h-px w-full bg-slate-100" />
              )}
            </div>
          );
        })}
      </div>

      <AnimatePresence>
        {isCompleted && (
          <motion.div
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-2 rounded-xl border border-slate-950 bg-slate-900 p-5 text-white shadow-md shadow-slate-900/10"
          >
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-[10px] font-bold uppercase tracking-widest opacity-70">Kết quả tổng quan</p>
                <h4 className="text-base font-black">
                  {completionSummary}
                </h4>
              </div>
              {gradableCount > 0 && (
                <div className="text-2xl font-black opacity-70">
                  {Math.round((score / gradableCount) * 100)}%
                </div>
              )}
            </div>
            {canRetryMissed && (
              <button
                type="button"
                onClick={handleRetryMissed}
                className="mt-4 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-teal-100 px-3 py-2 text-sm font-semibold text-teal-950 transition hover:bg-teal-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300 sm:w-auto"
              >
                <RotateCcw aria-hidden="true" className="h-4 w-4" />
                Làm lại câu sai
              </button>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

import { describe, expect, it } from "vitest";
import type { QuizQuestion } from "../../types/rag";
import { getQuizProgress, retryMissedAnswers } from "./quizProgress";

const questions: QuizQuestion[] = [
  { question: "Câu trắc nghiệm", options: ["A", "B"], correct_answer: "A", video_url: "", timestamp: "" },
  { question: "Câu đúng sai", question_type: "true_false", options: ["Đúng", "Sai"], correct_answer: "Đúng", video_url: "", timestamp: "" },
  { question: "Câu trả lời ngắn", question_type: "short_answer", options: [], correct_answer: "Gợi ý", video_url: "", timestamp: "" },
  { question: "Câu không có đáp án", options: ["A", "B"], video_url: "", timestamp: "" },
  { question: "Câu trắc nghiệm cuối", options: ["A", "B"], correct_answer: "B", video_url: "", timestamp: "" },
];

describe("tiến độ làm lại câu sai", () => {
  it("chỉ xóa lựa chọn sai và giữ nguyên số thứ tự của các câu", () => {
    const answers = { 0: "A", 1: "Sai", 2: "Bài làm", 3: "A", 4: "A" };
    const revealedAnswers = { 2: true };
    const progress = getQuizProgress(questions, answers, revealedAnswers);

    expect(progress).toEqual({
      gradableCount: 3,
      isCompleted: true,
      missedQuestionIndexes: [1, 4],
      score: 1,
    });
    const retry = retryMissedAnswers(answers, progress.missedQuestionIndexes);
    expect(retry).toEqual({ 0: "A", 2: "Bài làm", 3: "A" });
    expect(answers[1]).toBe("Sai");
    expect(getQuizProgress(questions, retry, revealedAnswers).isCompleted).toBe(false);

    const secondAttempt = { ...retry, 1: "Đúng", 4: "A" };
    const secondResult = getQuizProgress(questions, secondAttempt, revealedAnswers);
    expect(secondResult).toEqual({
      gradableCount: 3,
      isCompleted: true,
      missedQuestionIndexes: [4],
      score: 2,
    });
    const finalAttempt = { ...retryMissedAnswers(secondAttempt, secondResult.missedQuestionIndexes), 4: "B" };
    expect(getQuizProgress(questions, finalAttempt, revealedAnswers)).toEqual({
      gradableCount: 3,
      isCompleted: true,
      missedQuestionIndexes: [],
      score: 3,
    });
  });

  it("chờ nộp câu trả lời ngắn và hoàn thành bài không có câu tự chấm", () => {
    const shortAnswer = questions[2];
    const ungradedChoice = questions[3];
    const answers = { 0: "Bài làm", 1: "B" };

    expect(getQuizProgress([shortAnswer, ungradedChoice], answers, {}).isCompleted).toBe(false);
    expect(getQuizProgress([shortAnswer, ungradedChoice], answers, { 0: true })).toEqual({
      gradableCount: 0,
      isCompleted: true,
      missedQuestionIndexes: [],
      score: 0,
    });
    expect(getQuizProgress([], {}, {}).isCompleted).toBe(false);
  });

  it.each(["C", "Đúng "])("không chấm hoặc mở lại câu có đáp án ngoài lựa chọn (%j)", (answerKey) => {
    const question = {
      ...questions[0],
      options: ["Đúng", " Đúng ", "Sai"],
      correct_answer: answerKey,
    };
    for (const choice of question.options) {
      expect(getQuizProgress([question], { 0: choice }, {})).toEqual({
        gradableCount: 0,
        isCompleted: true,
        missedQuestionIndexes: [],
        score: 0,
      });
    }
  });
});

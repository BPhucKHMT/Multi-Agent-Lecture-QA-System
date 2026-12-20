import { describe, expect, it } from "vitest";
import type { QuizQuestion } from "../../types/rag";
import { getQuizProgress, retryMissedAnswers } from "./quizProgress";

const questions: QuizQuestion[] = [
  { question: "Multiple-choice question", options: ["A", "B"], correct_answer: "A", video_url: "", timestamp: "" },
  { question: "True/false question", question_type: "true_false", options: ["True", "False"], correct_answer: "True", video_url: "", timestamp: "" },
  { question: "Short-answer question", question_type: "short_answer", options: [], correct_answer: "Hint", video_url: "", timestamp: "" },
  { question: "Ungraded question", options: ["A", "B"], video_url: "", timestamp: "" },
  { question: "Final multiple-choice question", options: ["A", "B"], correct_answer: "B", video_url: "", timestamp: "" },
];

describe("retry missed quiz progress", () => {
  it("clears only incorrect answers and preserves question indices", () => {
    const answers = { 0: "A", 1: "False", 2: "Response", 3: "A", 4: "A" };
    const revealedAnswers = { 2: true };
    const progress = getQuizProgress(questions, answers, revealedAnswers);

    expect(progress).toEqual({
      gradableCount: 3,
      isCompleted: true,
      missedQuestionIndexes: [1, 4],
      score: 1,
    });
    const retry = retryMissedAnswers(answers, progress.missedQuestionIndexes);
    expect(retry).toEqual({ 0: "A", 2: "Response", 3: "A" });
    expect(answers[1]).toBe("False");
    expect(getQuizProgress(questions, retry, revealedAnswers).isCompleted).toBe(false);

    const secondAttempt = { ...retry, 1: "True", 4: "A" };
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

  it("waits for short-answer submission and completes quizzes with no auto-graded items", () => {
    const shortAnswer = questions[2];
    const ungradedChoice = questions[3];
    const answers = { 0: "Response", 1: "B" };

    expect(getQuizProgress([shortAnswer, ungradedChoice], answers, {}).isCompleted).toBe(false);
    expect(getQuizProgress([shortAnswer, ungradedChoice], answers, { 0: true })).toEqual({
      gradableCount: 0,
      isCompleted: true,
      missedQuestionIndexes: [],
      score: 0,
    });
    expect(getQuizProgress([], {}, {}).isCompleted).toBe(false);
  });

  it.each(["C", "True "])("does not grade or reopen questions whose answer key is not in options (%j)", (answerKey) => {
    const question = {
      ...questions[0],
      options: ["True", " True ", "False"],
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

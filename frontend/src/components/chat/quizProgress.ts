import type { QuizQuestion } from "../../types/rag";

export function getGradableAnswer(question: QuizQuestion) {
  if (question.question_type === "short_answer") return;
  const answer = question.correct_answer;
  if (answer && question.options.includes(answer)) return answer;
}

export function getQuizProgress(
  questions: QuizQuestion[],
  answers: Record<number, string>,
  revealedAnswers: Record<number, boolean>,
) {
  const missedQuestionIndexes: number[] = [];
  let gradableCount = 0;
  let score = 0;
  let isCompleted = questions.length > 0;

  questions.forEach((question, index) => {
    if (question.question_type === "short_answer") {
      isCompleted &&= Boolean(revealedAnswers[index]);
      return;
    }

    const answer = answers[index];
    isCompleted &&= Boolean(answer);
    const correctAnswer = getGradableAnswer(question);
    if (!correctAnswer) return;

    gradableCount += 1;
    if (answer === correctAnswer) {
      score += 1;
    } else if (answer) {
      missedQuestionIndexes.push(index);
    }
  });

  return { gradableCount, isCompleted, missedQuestionIndexes, score };
}

export function retryMissedAnswers(answers: Record<number, string>, missedQuestionIndexes: number[]) {
  const nextAnswers = { ...answers };
  for (const index of missedQuestionIndexes) delete nextAnswers[index];
  return nextAnswers;
}

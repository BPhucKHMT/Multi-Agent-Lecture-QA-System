import { useState } from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import type { AnswerFeedback, AnswerFeedbackRating } from "../../types/api";

type AnswerFeedbackControlsProps = {
  messageId: string;
  feedback?: AnswerFeedback | null;
  onSave: (messageId: string, rating: AnswerFeedbackRating) => Promise<void>;
  onRemove: (messageId: string) => Promise<void>;
};

export default function AnswerFeedbackControls({
  messageId,
  feedback,
  onSave,
  onRemove,
}: AnswerFeedbackControlsProps) {
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rating = feedback?.rating ?? null;

  async function handleToggle(nextRating: AnswerFeedbackRating) {
    if (isSaving) return;
    setError(null);
    setIsSaving(true);
    try {
      if (rating === nextRating) {
        await onRemove(messageId);
      } else {
        await onSave(messageId, nextRating);
      }
    } catch {
      setError("Could not save your feedback. Please try again.");
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <>
      <div role="group" aria-label="Answer feedback" className="inline-flex items-center gap-1.5">
        <button
          type="button"
          aria-label="Helpful"
          aria-pressed={rating === "up"}
          disabled={isSaving}
          onClick={() => void handleToggle("up")}
          className={`puq-button min-h-11 min-w-11 touch-manipulation px-2.5 ${
            rating === "up"
              ? "border-teal-800 bg-teal-50 text-teal-900 [&:not(:disabled)]:hover:bg-teal-100"
              : ""
          }`}
        >
          <ThumbsUp aria-hidden="true" className="h-4 w-4 shrink-0" />
        </button>
        <button
          type="button"
          aria-label="Not helpful"
          aria-pressed={rating === "down"}
          disabled={isSaving}
          onClick={() => void handleToggle("down")}
          className={`puq-button min-h-11 min-w-11 touch-manipulation px-2.5 ${
            rating === "down"
              ? "border-red-700 bg-red-50 text-red-900 [&:not(:disabled)]:hover:bg-red-100"
              : ""
          }`}
        >
          <ThumbsDown aria-hidden="true" className="h-4 w-4 shrink-0" />
        </button>
      </div>

      {error && (
        <p role="alert" className="basis-full text-sm text-red-700">
          {error}
        </p>
      )}
    </>
  );
}

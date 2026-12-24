import { useState } from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import type { AnswerFeedback, AnswerFeedbackRating } from "../../types/api";

type AnswerFeedbackControlsProps = {
  messageId: string;
  feedback?: AnswerFeedback | null;
  onSave: (messageId: string, rating: AnswerFeedbackRating, reason?: string | null) => Promise<AnswerFeedback>;
  onRemove: (messageId: string) => Promise<void>;
};

const MAX_REASON_LENGTH = 500;

export default function AnswerFeedbackControls({
  messageId,
  feedback,
  onSave,
  onRemove,
}: AnswerFeedbackControlsProps) {
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isEditingReason, setIsEditingReason] = useState(false);
  const [reasonDraft, setReasonDraft] = useState(feedback?.reason ?? "");
  const rating = feedback?.rating ?? null;

  async function handleToggle(nextRating: AnswerFeedbackRating) {
    if (isSaving) return;
    setError(null);
    setIsSaving(true);
    try {
      if (rating === nextRating) {
        await onRemove(messageId);
        setIsEditingReason(false);
        setReasonDraft("");
      } else {
        const saved = await onSave(messageId, nextRating, nextRating === "down" ? null : undefined);
        if (nextRating === "down") {
          setReasonDraft(saved.reason ?? "");
          setIsEditingReason(true);
        } else {
          setIsEditingReason(false);
          setReasonDraft("");
        }
      }
    } catch {
      setError("Could not save your feedback. Please try again.");
    } finally {
      setIsSaving(false);
    }
  }

  async function handleReasonSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSaving || rating !== "down") return;
    setError(null);
    setIsSaving(true);
    try {
      const saved = await onSave(messageId, "down", reasonDraft.trim() || null);
      setReasonDraft(saved.reason ?? "");
      setIsEditingReason(false);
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

      {rating === "down" && isEditingReason && (
        <form
          onSubmit={(event) => void handleReasonSubmit(event)}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setIsEditingReason(false);
              setReasonDraft(feedback?.reason ?? "");
            }
          }}
          className="flex basis-full flex-wrap items-center gap-2 pt-1"
        >
          <input
            type="text"
            value={reasonDraft}
            onChange={(event) => setReasonDraft(event.target.value)}
            maxLength={MAX_REASON_LENGTH}
            aria-label="Optional reason why this answer was not helpful"
            placeholder="Optional: what was missing or wrong?"
            disabled={isSaving}
            className="puq-field min-w-0 flex-1 text-sm sm:max-w-md"
          />
          <button
            type="submit"
            disabled={isSaving}
            className="puq-button puq-button-primary min-h-11 touch-manipulation"
          >
            Save
          </button>
          <button
            type="button"
            disabled={isSaving}
            onClick={() => {
              setIsEditingReason(false);
              setReasonDraft(feedback?.reason ?? "");
            }}
            className="puq-button min-h-11 touch-manipulation"
          >
            Cancel
          </button>
        </form>
      )}

      {rating === "down" && !isEditingReason && (
        <div className="flex basis-full flex-wrap items-center gap-2 text-xs text-slate-600">
          {feedback?.reason && (
            <p className="min-w-0 [overflow-wrap:anywhere]">Note: {feedback.reason}</p>
          )}
          <button
            type="button"
            disabled={isSaving}
            onClick={() => {
              setReasonDraft(feedback?.reason ?? "");
              setIsEditingReason(true);
            }}
            className="font-semibold text-teal-800 underline underline-offset-2 hover:text-teal-900"
          >
            {feedback?.reason ? "Edit note" : "Add note"}
          </button>
        </div>
      )}

      {error && (
        <p role="alert" className="basis-full text-sm text-red-700">
          {error}
        </p>
      )}
    </>
  );
}

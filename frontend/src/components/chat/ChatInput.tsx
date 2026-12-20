import { FormEvent, useState, type Ref } from "react";
import { ArrowUp, LoaderCircle } from "lucide-react";

type ChatContextPill = {
  title: string;
};

type ChatInputProps = {
  disabled?: boolean;
  inputRef?: Ref<HTMLInputElement>;
  onSubmit: (prompt: string) => Promise<void>;
  contextPill?: ChatContextPill | null;
  onClearContextPill?: () => void;
};

export default function ChatInput({
  disabled = false,
  inputRef,
  onSubmit,
  contextPill = null,
  onClearContextPill,
}: ChatInputProps) {
  const [value, setValue] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const prompt = value.trim();

    if (!prompt || disabled || isSubmitting) {
      return;
    }

    setValue("");
    setIsSubmitting(true);
    try {
      await onSubmit(prompt);
    } finally {
      setIsSubmitting(false);
    }
  };

  const blocked = disabled || isSubmitting;

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-xl border border-slate-500/80 bg-white p-1.5 focus-within:border-teal-700"
    >
      {contextPill && (
        <div className="flex items-center gap-2 border-b border-slate-200 px-2 pb-1 text-sm text-slate-700">
          <span className="min-w-0 flex-1 break-words">
            Context: {contextPill.title}
          </span>
          <button
            type="button"
            onClick={onClearContextPill}
            className="min-h-11 shrink-0 rounded-md px-2 font-semibold text-teal-800 hover:bg-teal-50"
          >
            Remove
          </button>
        </div>
      )}

      <div className="flex items-center gap-2">
        <input
          aria-label="Question"
          ref={inputRef}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder={contextPill ? "Ask about this lecture…" : "Ask a question about a lecture…"}
          className="min-h-11 min-w-0 flex-1 rounded-md bg-transparent px-2 text-base text-slate-900 placeholder:text-slate-500 focus-visible:-outline-offset-2"
          readOnly={blocked}
        />
        <button
          type="submit"
          aria-label="Send question"
          disabled={blocked || !value.trim()}
          className="puq-button puq-button-primary h-11 w-11 shrink-0 px-0 disabled:border-slate-100 disabled:bg-slate-100 disabled:text-slate-500 disabled:opacity-100"
        >
          {isSubmitting ? (
            <LoaderCircle aria-hidden="true" className="h-4 w-4 motion-safe:animate-spin" />
          ) : (
            <ArrowUp aria-hidden="true" className="h-5 w-5" />
          )}
        </button>
      </div>
    </form>
  );
}

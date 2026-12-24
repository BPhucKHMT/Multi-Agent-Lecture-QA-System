// @vitest-environment happy-dom

import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import AnswerFeedbackControls from "./AnswerFeedbackControls";
import type { AnswerFeedback } from "../../types/api";

function renderControls(props: {
  feedback?: AnswerFeedback | null;
  onSave: (messageId: string, rating: "up" | "down", reason?: string | null) => Promise<AnswerFeedback>;
  onRemove: (messageId: string) => Promise<void>;
}) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  const render = (nextProps = props) => {
    act(() => {
      root.render(
        <AnswerFeedbackControls
          messageId="msg-1"
          feedback={nextProps.feedback}
          onSave={nextProps.onSave}
          onRemove={nextProps.onRemove}
        />,
      );
    });
  };
  render();
  return {
    container,
    render,
    unmount: () => {
      act(() => root.unmount());
      container.remove();
    },
  };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("AnswerFeedbackControls", () => {
  it("toggles helpful rating on and off with aria-pressed", async () => {
    let feedback: AnswerFeedback | null = null;
    const onSave = vi.fn(async (_id, rating) => {
      feedback = { rating, reason: null };
      return feedback;
    });
    const onRemove = vi.fn(async () => {
      feedback = null;
    });

    const view = renderControls({ feedback, onSave, onRemove });
    try {
      const up = view.container.querySelector('button[aria-label="Helpful"]') as HTMLButtonElement;
      const down = view.container.querySelector('button[aria-label="Not helpful"]') as HTMLButtonElement;
      expect(up.getAttribute("aria-pressed")).toBe("false");
      expect(down.getAttribute("aria-pressed")).toBe("false");

      await act(async () => { up.click(); });
      view.render({ feedback, onSave, onRemove });
      expect(onSave).toHaveBeenCalledExactlyOnceWith("msg-1", "up", undefined);
      expect(up.getAttribute("aria-pressed")).toBe("true");
      expect(down.getAttribute("aria-pressed")).toBe("false");

      await act(async () => { up.click(); });
      view.render({ feedback, onSave, onRemove });
      expect(onRemove).toHaveBeenCalledExactlyOnceWith("msg-1");
      expect(up.getAttribute("aria-pressed")).toBe("false");
    } finally {
      view.unmount();
    }
  });

  it("saves thumbs down immediately and allows an optional short reason", async () => {
    let feedback: AnswerFeedback | null = null;
    const onSave = vi.fn(async (_id, rating, reason) => {
      feedback = { rating, reason: reason ?? null };
      return feedback;
    });
    const onRemove = vi.fn(async () => { feedback = null; });

    const view = renderControls({ feedback, onSave, onRemove });
    try {
      const down = view.container.querySelector('button[aria-label="Not helpful"]') as HTMLButtonElement;
      await act(async () => { down.click(); });
      view.render({ feedback, onSave, onRemove });

      expect(onSave).toHaveBeenCalledWith("msg-1", "down", null);
      const input = view.container.querySelector('input[type="text"]') as HTMLInputElement;
      expect(input).not.toBeNull();
      expect(input.maxLength).toBe(500);

      act(() => {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")!.set!;
        setter.call(input, "Missing example");
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      const form = view.container.querySelector("form") as HTMLFormElement;
      await act(async () => { form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); });
      view.render({ feedback, onSave, onRemove });

      expect(onSave).toHaveBeenLastCalledWith("msg-1", "down", "Missing example");
      expect(view.container.textContent).toContain("Note: Missing example");
      expect(view.container.querySelector("form")).toBeNull();
    } finally {
      view.unmount();
    }
  });

  it("shows a visible error alert and preserves pressed state when saving fails", async () => {
    const onSave = vi.fn().mockRejectedValue(new Error("network"));
    const onRemove = vi.fn().mockRejectedValue(new Error("network"));

    const view = renderControls({ feedback: { rating: "up", reason: null }, onSave, onRemove });
    try {
      const up = view.container.querySelector('button[aria-label="Helpful"]') as HTMLButtonElement;
      await act(async () => { up.click(); });

      expect(up.getAttribute("aria-pressed")).toBe("true");
      const alert = view.container.querySelector('[role="alert"]');
      expect(alert?.textContent).toContain("Could not save your feedback");
    } finally {
      view.unmount();
    }
  });
});

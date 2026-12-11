// @vitest-environment happy-dom

import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import MarkdownRenderer from "./MarkdownRenderer";

it("keeps copy feedback tied to the displayed code snapshot", async () => {
  let finishWrite!: () => void;
  const pending = new Promise<void>((resolve) => { finishWrite = resolve; });
  const writeText = vi.spyOn(navigator.clipboard, "writeText")
    .mockReturnValueOnce(pending)
    .mockResolvedValue(undefined);
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const container = document.createElement("div");
  const root = createRoot(container);
  const render = (code: string) =>
    act(() => root.render(<MarkdownRenderer content={"```python\n" + code} isStreaming />));
  const getButton = () => container.querySelector<HTMLButtonElement>('button[aria-label="Sao chép mã"]')!;
  const announcement = () => container.querySelector('[role="status"]')!.textContent;

  try {
    render("print(1");
    const button = getButton();
    act(() => button.click());
    expect(writeText).toHaveBeenNthCalledWith(1, "print(1");
    expect(button.getAttribute("aria-disabled")).toBe("true");

    render("print(1)");
    expect(getButton()).toBe(button);
    expect(container.querySelector("pre")?.textContent).toContain("print(1)");
    await act(async () => finishWrite());
    expect(button.textContent).toBe("Sao chép");
    expect(announcement()).toBe("");

    await act(async () => button.click());
    expect(writeText).toHaveBeenNthCalledWith(2, "print(1)");
    expect(button.textContent).toBe("Đã sao chép!");
    expect(announcement()).toBe("Đã sao chép!");

    render("print(1)\nprint(2)");
    expect(getButton()).toBe(button);
    expect(button.textContent).toBe("Sao chép");
    expect(announcement()).toBe("");
  } finally {
    act(() => root.unmount());
    writeText.mockRestore();
    vi.unstubAllGlobals();
  }
});

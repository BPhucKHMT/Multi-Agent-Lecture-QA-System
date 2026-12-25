// @vitest-environment happy-dom

import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import MarkdownRenderer from "./MarkdownRenderer";

it.each(["before change", "while changed", "after return"])("expires copy feedback when the write settles %s", async (settlement) => {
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
  const getButton = () => container.querySelector<HTMLButtonElement>('button[aria-label="Copy code"]')!;
  const announcement = () => container.querySelector('[role="status"]')!.textContent;
  const finish = () => act(async () => finishWrite());

  try {
    render("print(1)");
    const button = getButton();
    act(() => button.click());
    expect(writeText).toHaveBeenNthCalledWith(1, "print(1)");
    expect(button.getAttribute("aria-disabled")).toBe("true");

    if (settlement === "before change") {
      await finish();
      expect(button.textContent).toBe("Copied!");
      expect(announcement()).toBe("Copied!");
    }

    render("print(1)\n``");
    expect(getButton()).toBe(button);
    expect(container.querySelector("pre")?.textContent).toBe("print(1)\n``");
    if (settlement === "while changed") await finish();
    expect(button.textContent).toBe(settlement === "after return" ? "Copying…" : "Copy");
    expect(announcement()).toBe("");

    render("print(1)\n```");
    expect(getButton()).toBe(button);
    expect(container.querySelector("pre")?.textContent).toBe("print(1)");
    if (settlement === "after return") {
      expect(button.getAttribute("aria-disabled")).toBe("true");
      act(() => button.click());
      expect(writeText).toHaveBeenCalledTimes(1);
      await finish();
    }
    expect(button.textContent).toBe("Copy");
    expect(announcement()).toBe("");

    await act(async () => button.click());
    expect(writeText).toHaveBeenNthCalledWith(2, "print(1)");
    expect(button.textContent).toBe("Copied!");
    expect(announcement()).toBe("Copied!");
  } finally {
    act(() => root.unmount());
    writeText.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("links citations but copies code with its indexes unchanged", async () => {
  const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue(undefined);
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const container = document.createElement("div");
  const root = createRoot(container);
  const response = {
    type: "rag" as const, text: "", video_url: ["https://youtu.be/a"], title: ["A"],
    filename: ["a.txt"], start_timestamp: [""], end_timestamp: [""], confidence: ["medium" as const],
  };

  try {
    act(() => root.render(
      <MarkdownRenderer content={"See [0].\n\n```python\nprobs[0]\n```"} response={response} />,
    ));
    await act(async () => container.querySelector<HTMLButtonElement>('button[aria-label="Copy code"]')!.click());

    expect(writeText).toHaveBeenCalledWith("probs[0]");
    expect(container.querySelector("a")?.getAttribute("href")).toBe("https://youtu.be/a");
  } finally {
    act(() => root.unmount());
    writeText.mockRestore();
    vi.unstubAllGlobals();
  }
});

// @vitest-environment happy-dom

import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import MessageList from "../components/chat/MessageList";
import * as chatApi from "../lib/api/chat";
import { ConversationStoreProvider, useConversationStore } from "./conversationStore";

it("keeps loading through an invisible frame and preserves it in the answer", async () => {
  let store!: ReturnType<typeof useConversationStore>;
  let publishToken!: (text: string) => void;
  let finishStream!: () => void;
  let frame!: FrameRequestCallback;
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frame = callback;
    return 1;
  });
  vi.spyOn(chatApi, "fetchChatSessions").mockResolvedValue([]);
  vi.spyOn(chatApi, "streamChat").mockImplementation((_request, onToken) => {
    publishToken = onToken;
    return new Promise<void>((resolve) => { finishStream = resolve; });
  });

  function Chat() {
    store = useConversationStore();
    return <MessageList messages={store.messages} isLoading={store.isLoading} streamingStatus={store.streamingStatus} />;
  }

  const container = document.createElement("div");
  const root = createRoot(container);
  try {
    act(() => root.render(<MemoryRouter><ConversationStoreProvider><Chat /></ConversationStoreProvider></MemoryRouter>));
    let sending!: Promise<void>;
    act(() => { sending = store.sendPrompt("Câu hỏi"); });

    act(() => { publishToken("\u200b"); frame(0); });
    expect(store.messages.at(-1)?.content).toBe("\u200b");
    expect(store.isLoading).toBe(true);
    expect(container.textContent).toContain("Đang gửi yêu cầu...");
    expect(container.querySelector(".puq-cursor")).toBeNull();

    act(() => { publishToken("Xin chào"); frame(16); });
    expect(store.messages.at(-1)?.content).toBe("\u200bXin chào");
    expect(store.isLoading).toBe(false);
    expect(container.textContent).toContain("\u200bXin chào");
    expect(container.textContent).not.toContain("Đang gửi yêu cầu...");
    expect(container.querySelector(".puq-cursor")).not.toBeNull();

    await act(async () => { finishStream(); await sending; });
  } finally {
    act(() => root.unmount());
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  }
});

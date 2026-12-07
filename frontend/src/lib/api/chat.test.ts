import { describe, expect, it, vi } from "vitest";
import { normalizeRagResponse, streamChat } from "./chat";

describe("normalizeRagResponse", () => {
  it("returns strict defaults for missing rag metadata arrays", () => {
    expect(
      normalizeRagResponse({
        text: "hello",
        type: "direct",
      }),
    ).toEqual({
      text: "hello",
      video_url: [],
      title: [],
      filename: [],
      start_timestamp: [],
      end_timestamp: [],
      confidence: [],
      type: "direct",
    });
  });
});

it("reports an error frame from a successful HTTP streaming response", async () => {
  vi.stubGlobal("localStorage", { getItem: () => null });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
    new Response('data: {"type":"error","content":"Agent bị lỗi"}\n\ndata: [DONE]\n\n', {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    }),
  ));

  try {
    const errors: Error[] = [];
    await streamChat(
      { conversation_id: "c1", user_message: "Tạo quiz" },
      () => {},
      () => {},
      () => {},
      () => {},
      (error) => { errors.push(error); },
    );

    expect(errors.map((error) => error.message)).toEqual(["Agent bị lỗi"]);
  } finally {
    vi.unstubAllGlobals();
  }
});

it.each([
  'data: {"type":"status","status":"Đang chuẩn bị"}\n\n',
  'data: {"type":"token","content":"Chưa xong"}\n\n',
  'data: {"type":"metadata","conversation_id":"c1","response":{"type":"direct","text":"Đã lưu"}}\n\n',
  'data: [DONE]\n\n',
])("rejects an incomplete chat stream (%s)", async (body) => {
  vi.stubGlobal("localStorage", { getItem: () => null });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body)));
  const metadata = vi.fn();
  const error = vi.fn();

  try {
    await streamChat({ conversation_id: "c1", user_message: "Hỏi" }, vi.fn(), metadata, vi.fn(), vi.fn(), error);
    expect(metadata).not.toHaveBeenCalled();
    expect(error).toHaveBeenCalledOnce();
  } finally {
    vi.unstubAllGlobals();
  }
});

it("submits metadata only after the complete terminal frame and releases the reader", async () => {
  vi.stubGlobal("localStorage", { getItem: () => null });
  const encoder = new TextEncoder();
  const input = encoder.encode(
    'data: {"type":"token","content":"Chào"}\r\n\r\n' +
    'data: {"type":"metadata","conversation_id":"c1","response":{"type":"direct","text":"Chào"}}\r\n\r\n' +
    'data: [DONE]\r\n\r\n',
  );
  let offset = 0;
  const cancel = vi.fn();
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (offset < input.length) {
        controller.enqueue(input.subarray(offset, ++offset));
      }
    },
    cancel,
  });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body)));
  const token = vi.fn();
  const metadata = vi.fn();
  const error = vi.fn();

  try {
    await streamChat({ conversation_id: "c1", user_message: "Hỏi" }, token, metadata, vi.fn(), vi.fn(), error);
    expect(token).toHaveBeenCalledExactlyOnceWith("Chào");
    expect(metadata).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ text: "Chào" }), "c1");
    expect(error).not.toHaveBeenCalled();
    expect(cancel).toHaveBeenCalledOnce();
    expect(body.locked).toBe(false);
  } finally {
    vi.unstubAllGlobals();
  }
});

it("cancels the reader and suppresses retry errors after a context change", async () => {
  vi.stubGlobal("localStorage", { getItem: () => null });
  const controller = new AbortController();
  const cancel = vi.fn();
  const body = new ReadableStream<Uint8Array>({
    start(stream) {
      stream.enqueue(new TextEncoder().encode('data: {"type":"token","content":"Đang trả lời"}\n\n'));
    },
    cancel,
  });
  const fetchMock = vi.fn().mockResolvedValue(new Response(body));
  vi.stubGlobal("fetch", fetchMock);
  const metadata = vi.fn();
  const error = vi.fn();

  try {
    await streamChat(
      { conversation_id: "c1", user_message: "Hỏi" },
      () => controller.abort(),
      metadata, vi.fn(), vi.fn(), error, controller.signal,
    );
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    expect(cancel).toHaveBeenCalledOnce();
    expect(body.locked).toBe(false);
    expect(metadata).not.toHaveBeenCalled();
    expect(error).not.toHaveBeenCalled();
  } finally {
    vi.unstubAllGlobals();
  }
});

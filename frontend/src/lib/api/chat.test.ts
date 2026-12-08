import { describe, expect, it, vi } from "vitest";
import { normalizeRagResponse, streamChat } from "./chat";

const mathResponse = (content: string, goal = "Tìm x") => ({
  type: "math", text: "Lời giải",
  math_data: {
    goal, steps: [{ title: "", content }],
    verification: { status: "warning", details: "Chưa kiểm chứng." },
  },
});

const quizResponse = (fields: Record<string, unknown> = {}) => ({
  type: "quiz", text: "Câu hỏi", quizzes: [{
    question: "Đáp án nào đúng?", options: ["A", "B"], video_url: "", timestamp: "", ...fields,
  }],
});

const tutorResponse = (urls: string[], text: string) => ({
  type: "rag", text, video_url: urls,
  title: urls.map(() => ""), filename: urls.map(() => ""), start_timestamp: urls.map(() => ""),
  end_timestamp: urls.map(() => ""), confidence: urls.map(() => "zero"),
});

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

  it("keeps safe legacy citations and falls back to text for invalid rich metadata", () => {
    const result = normalizeRagResponse({
      text: "Câu trả lời [0]",
      type: "math",
      video_url: ["https://example.test"],
      title: ["Bài giảng"],
      start_timestamp: [{ invalid: true }],
      math_data: { goal: "Giải bài toán", steps: [null] },
    });
    expect(result).toMatchObject({
      text: "Câu trả lời [0]",
      video_url: ["https://example.test"],
      title: ["Bài giảng"],
      start_timestamp: [""],
      end_timestamp: [""],
      math_data: undefined,
    });
  });

  it("keeps legacy text when rich metadata is blank or unselectable", () => {
    expect(normalizeRagResponse(mathResponse(" "))).toMatchObject({ text: "Lời giải", math_data: undefined });
    expect(normalizeRagResponse(quizResponse({ options: ["", "B"] }))).toMatchObject({
      text: "Câu hỏi", quizzes: undefined,
    });
  });

  it("normalizes visible choices and keeps unsafe legacy quizzes in Markdown", () => {
    expect(normalizeRagResponse(quizResponse({
      question: "\uFEFFĐáp án\u0085nào đúng?\u200B\u2060",
      options: ["\uFEFFĐu\u200B\u2060\u0301ng ", "S\u200dai"],
      correct_answer: "Đúng\u2060 ",
    })).quizzes).toMatchObject([{
      question: "Đáp án nào đúng?", options: ["Đúng", "S\u200dai"], correct_answer: "Đúng",
    }]);
    const invalid = quizResponse({ video_url: "example.test/lecture", timestamp: "01:30" });
    expect(normalizeRagResponse(invalid)).toMatchObject({ text: invalid.text, quizzes: undefined });
    expect(normalizeRagResponse(quizResponse({ options: ["\u200BĐúng", "Đúng", "Sai"] })).quizzes).toBeUndefined();
  });
});

it.each([
  { type: "math", text: "Kết quả lỗi" },
  { type: "math", text: "Lời giải", math_data: {
    goal: "Mục tiêu",
    steps: [{ title: "Bước 1", content: "Nội dung" }],
    verification: { status: "success", details: { invalid: true } },
  } },
  mathResponse(" \n "),
  mathResponse("\uFEFF"),
  mathResponse("\u2060"),
  mathResponse("\u2066\u2069"),
  mathResponse("$x=1$", "\u0085\uFEFF"),
  mathResponse("$x=1$", "\u2060"),
  mathResponse("$x=1$", "\u061c"),
  { type: "direct", text: "\u200B\uFEFF" },
  { type: "direct", text: "\u2060" },
  { type: "direct", text: "\u200e\u200f" },
  { type: "quiz", text: "Câu hỏi", quizzes: [{ question: "Hỏi?", options: [null] }] },
  quizResponse({ question: "" }),
  quizResponse({ options: [" ", "B"] }),
  quizResponse({ options: [] }),
  quizResponse({ correct_answer: "C" }),
  quizResponse({ options: ["Đúng", " Đúng ", "Sai"], correct_answer: "Đúng" }),
  quizResponse({ options: ["\uFEFFA", "A", "B", "C"] }),
  quizResponse({ question: "\uFEFF\u0085" }),
  quizResponse({ question: "\u200B" }),
  quizResponse({ options: ["\u200B", "Sai"] }),
  quizResponse({ options: ["\u200BĐúng", "Đúng", "Sai"], correct_answer: "Đúng" }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "\u200B" }),
  quizResponse({ question: "\u2060" }),
  quizResponse({ options: ["\u2060", "Sai"] }),
  quizResponse({ options: ["\u2060Đúng", "Đúng", "Sai"], correct_answer: "Đúng" }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "\u2060" }),
  quizResponse({ question: "\u200e" }),
  quizResponse({ options: ["\u200f", "Sai"] }),
  quizResponse({ options: ["\u200eĐúng", "Đúng", "Sai"], correct_answer: "Đúng" }),
  quizResponse({ options: ["\u061cĐúng", "\u2067Đúng\u2069", "Sai"] }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "\u202a\u202c" }),
  quizResponse({ video_url: "https://example.test:443\u0085" }),
  quizResponse({ video_url: "example.test/lecture", timestamp: "01:30" }),
  quizResponse({ video_url: "https://example.test/lecture", timestamp: "01:70" }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: " " }),
  { type: "rag", text: "Trả lời [0]", video_url: ["https://example.test"], title: ["Bài giảng"] },
  tutorResponse([], "Đọc bài giảng [2]."),
  tutorResponse([""], "Đọc bài giảng [0]."),
  tutorResponse(["javascript:alert(1)"], "Đọc bài giảng [0]."),
  tutorResponse(["example.test/video"], "Đọc bài giảng [0]."),
  tutorResponse(["//example.test/video"], "Đọc bài giảng [0]."),
  tutorResponse(["https://example.test:443\u0085"], "Đọc bài giảng [0]."),
  tutorResponse(["https://example.test/video"], "Dùng `a[42]` [100]."),
  tutorResponse([], "- Bước 1:\n\n    Đọc [2]."),
  tutorResponse([], "Giá $5, đọc [0]."),
  tutorResponse([], "So sánh $5 và $$10, đọc [0]."),
  tutorResponse([], "$$a[42]$$ rồi đọc [0]."),
  tutorResponse([], "Xem https://example.test/items?$filter=x rồi đọc [42] và đặt $x=1$."),
  tutorResponse([], "Xem https://example.test/a(b?$filter=x rồi đọc [42] và đặt $x=1$."),
  tutorResponse([], "Xem www.example.test/a(b?$filter=x rồi đọc [42] và đặt $x=1$."),
  tutorResponse([], "Xem www.example.test/items?$filter=x rồi đọc [42] và đặt $x=1$."),
  tutorResponse([], "Xem https://docs_internal.sub.example/a?$filter=x rồi đọc [42] và đặt $x=1$."),
  tutorResponse([], "Xem [https://example.test/lecture] rồi đọc [0]."),
  tutorResponse([], "Xem example.test/items[42]/details."),
])("rejects unusable final metadata even when followed by [DONE]", async (response) => {
  vi.stubGlobal("localStorage", { getItem: () => null });
  const frame = { type: "metadata", conversation_id: "c1", response };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(`data: ${JSON.stringify(frame)}\n\ndata: [DONE]\n\n`)));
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

it.each([
  mathResponse("$x=1$"),
  quizResponse(),
  quizResponse({ correct_answer: "B" }),
  quizResponse({ question: "Chọn \u2067Đúng\u2069", options: ["\u200eĐúng", "S\u200dai"], correct_answer: "\u200fĐúng" }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "Phép cộng" }),
  quizResponse({ video_url: "https://example.test/lecture", timestamp: "1:20" }),
  tutorResponse(["", "https://example.test/video"], "Dùng `a[100]` [1].\n\n~~~js\narr[200]\n~~~~\n\n    arr[300]\n"),
  tutorResponse(["https://example.test/video"], "Dùng $a[42]$ rồi xem bài giảng [0]."),
  tutorResponse(["https://example.test/video"], "> - $$\n>   a[42]\n>   $$$\n\nGiá $5, đọc [0]."),
  tutorResponse(["https://example.test/video"], "$$$a[42]$$$ rồi đọc [0]."),
  tutorResponse(["https://example.test/video"], "Xem https://example.test/items[42]/details rồi đọc [0]."),
  tutorResponse(["https://example.test/video"], "Xem www.example.test/items[42]/details rồi đọc [0]."),
  tutorResponse(["https://example.test/video?price=$5"], "Giá $5, đọc [0]."),
  tutorResponse(["https://example.test/video"], "Xem https://example.test/a(b?$filter=x rồi đọc [0] và đặt $a[42]$."),
  tutorResponse([], "Xem https://docs_internal.example/a?$filter=x rồi đọc [42] và đặt $x=1$."),
  tutorResponse([], "Xem https://docs.example_internal/a?$filter=x rồi đọc [42] và đặt $x=1$."),
  tutorResponse(["https://example.test/video"], "Xem [https://example.test/lecture] rồi đọc [0]."),
])("completes usable metadata when followed by [DONE]", async (response) => {
  vi.stubGlobal("localStorage", { getItem: () => null });
  const frame = { type: "metadata", conversation_id: "c1", response };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(`data: ${JSON.stringify(frame)}\n\ndata: [DONE]\n\n`)));
  const metadata = vi.fn();
  const error = vi.fn();

  try {
    await streamChat({ conversation_id: "c1", user_message: "Hỏi" }, vi.fn(), metadata, vi.fn(), vi.fn(), error);
    expect(metadata).toHaveBeenCalledExactlyOnceWith(expect.objectContaining(response), "c1");
    expect(error).not.toHaveBeenCalled();
  } finally {
    vi.unstubAllGlobals();
  }
});

it("lets a healthy chat stream outlive the API request timeout", async () => {
  vi.stubEnv("VITE_API_TIMEOUT_MS", "10");
  vi.useFakeTimers();
  vi.stubGlobal("localStorage", { getItem: () => null });
  let writer!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start(controller) { writer = controller; } });
  const send = (data: string) => writer.enqueue(new TextEncoder().encode(`data: ${data}\n\n`));
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body)));
  const metadata = vi.fn();
  const error = vi.fn();

  try {
    const request = streamChat({ conversation_id: "c1", user_message: "Hỏi" }, vi.fn(), metadata, vi.fn(), vi.fn(), error);
    send('{"type":"token","content":"Đang trả lời"}');
    await vi.advanceTimersByTimeAsync(20);
    if (!error.mock.calls.length) {
      send('{"type":"metadata","conversation_id":"c1","response":{"type":"direct","text":"Đã xong"}}');
      send("[DONE]");
    }
    await request;
    expect(error).not.toHaveBeenCalled();
    expect(metadata).toHaveBeenCalledOnce();
  } finally {
    vi.useRealTimers();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  }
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

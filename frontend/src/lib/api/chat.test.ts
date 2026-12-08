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

  it("preserves display strings and exact grading values for legacy quizzes", () => {
    const payload = quizResponse({
      question: "Đáp án nào đúng? اِختر",
      options: ["Sai", "S\u200dai", " Đu\u0301ng "],
      correct_answer: "Sai",
    });
    expect(normalizeRagResponse(payload).quizzes).toEqual(payload.quizzes);
    const invalid = quizResponse({ video_url: "example.test/lecture", timestamp: "01:30" });
    expect(normalizeRagResponse(invalid)).toMatchObject({ text: invalid.text, quizzes: undefined });
  });

  it.each([
    [{ options: ["abc", "\u202Ecba\u202C", "xyz"], correct_answer: "abc" },
      { options: ["abc", "\u202Ecba\u202C", "xyz"], correct_answer: "abc" }],
    [{
      question: "\u202E\u2067اِختر\u2069\u202C",
      options: ["نَعَ\u200Dم", "لا"], correct_answer: "\u202Bنَعَ\u200Dم\u202C",
      explanation: "\u202Dشرح\u202C", video_title: "\u202Aدرس\u202C",
    }, {
      question: "\u2067اِختر\u2069", options: ["نَعَ\u200Dم", "لا"], correct_answer: "\u202Bنَعَ\u200Dم\u202C",
      explanation: "شرح", video_title: "درس",
    }],
  ])("preserves raw Quiz grading values while cleaning display-only fields", (fields, expected) => {
    const text = "Markdown \u202Ecba\u202C";
    expect(normalizeRagResponse({ ...quizResponse(fields), text }))
      .toMatchObject({ text, quizzes: [expected] });
  });
});

it("preserves the exact Quiz choice in SSE and history and ignores invisible optional text", async () => {
  const answer = "\u202Eabc\u202C";
  const options = ["abc", answer];
  const response = quizResponse({
    options, correct_answer: answer, video_url: "https://example.test/lecture",
    video_title: "\u200D", explanation: "\u200C",
  });
  const expected = { ...response.quizzes[0], video_title: "", explanation: "" };
  const metadata = vi.fn();
  const error = vi.fn();
  const frame = { type: "metadata", conversation_id: "c1", response };
  vi.stubGlobal("localStorage", { getItem: () => null });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(`data: ${JSON.stringify(frame)}\n\ndata: [DONE]\n\n`)));

  try {
    await streamChat({ conversation_id: "c1", user_message: "Hỏi" }, vi.fn(), metadata, vi.fn(), vi.fn(), error);
    expect(error).not.toHaveBeenCalled();
    expect(metadata).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ quizzes: [expected] }), "c1");
    const history = normalizeRagResponse(response);
    expect(history.quizzes).toEqual([expected]);
    const [question] = history.quizzes ?? [];
    expect(question.options.flatMap((option, index) => option === question.correct_answer ? [index] : [])).toEqual([1]);
  } finally {
    vi.unstubAllGlobals();
  }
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
  quizResponse({ question: "\uFEFF\u0085" }),
  quizResponse({ question: "\u200B" }),
  quizResponse({ options: ["\u200B", "Sai"] }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "\u200B" }),
  quizResponse({ question: "\u2060" }),
  quizResponse({ options: ["\u2060", "Sai"] }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "\u2060" }),
  quizResponse({ question: "\u200e" }),
  quizResponse({ options: ["\u200f", "Sai"] }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "\u202a\u202c" }),
  quizResponse({ question: "\u200d" }),
  quizResponse({ options: ["\u200c", "Sai"] }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "\u200c\u200d" }),
  quizResponse({ video_url: "https://example.test:443\u0085" }),
  quizResponse({ video_url: "example.test/lecture", timestamp: "01:30" }),
  quizResponse({ video_url: "https://example.test/lecture", timestamp: "01:70" }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: " " }),
  { type: "rag", text: "Trả lời [0]", video_url: ["https://example.test"], title: ["Bài giảng"] },
  tutorResponse(["javascript:alert(1)"], "Đọc bài giảng."),
  tutorResponse(["example.test/video"], "Đọc bài giảng [0]."),
  tutorResponse(["//example.test/video"], "Đọc bài giảng [0]."),
  tutorResponse(["https://example.test:443\u0085"], "Đọc bài giảng [0]."),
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
  quizResponse({ options: ["Sai", "S\u200dai"], correct_answer: "Sai" }),
  quizResponse({ options: ["Đúng", " Đúng ", "Sai"], correct_answer: "C" }),
  quizResponse({ question: "Chọn \u2067Đúng\u2069", options: ["\u200eĐúng", "S\u200dai"], correct_answer: "\u200fĐúng" }),
  quizResponse({ question: "\u2067اِختر\u2069", options: ["نَعَ\u200Dم", "لا"], correct_answer: "نَعَ\u200Dم" }),
  quizResponse({ question_type: "short_answer", options: [], correct_answer: "Phép cộng" }),
  quizResponse({ video_url: "https://example.test/lecture", timestamp: "1:20" }),
  tutorResponse(["", "https://example.test/video"], "Dùng `a[100]` [1].\n\n~~~js\narr[200]\n~~~~\n\n    arr[300]\n"),
  tutorResponse(["https://example.test/video"], "Dùng $a[42]$ rồi xem bài giảng [0]."),
  tutorResponse(["https://example.test/video"], "> - $$\n>   a[42]\n>   $$$\n\nGiá $5, đọc [0]."),
  tutorResponse(["https://example.test/video?price=$5"], "Giá $5, đọc [0]."),
  tutorResponse(["https://example.test/video"], "Xem [https://example.test/a?$filter=x] rồi đọc [0] và đặt $a[42]$."),
  tutorResponse([], "Đọc bài giảng [2]."),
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

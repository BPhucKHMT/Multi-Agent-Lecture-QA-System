import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { summarizeVideo } from "./videos";

describe("summarizeVideo", () => {
  beforeEach(() => {
    vi.stubGlobal("localStorage", { getItem: () => null });
  });

  afterEach(() => vi.unstubAllGlobals());

  it.each([
    [422, "Mã video không hợp lệ."],
    [404, "Không tìm thấy bản chép lời cho video này."],
    [503, "Dịch vụ tóm tắt tạm thời không khả dụng. Vui lòng thử lại."],
  ])("shows a localized summary error for HTTP %i", async (status, message) => {
    vi.stubGlobal("fetch", async () => new Response(null, { status }));

    await expect(summarizeVideo({ video_id: "lecture" })).rejects.toThrow(message);
  });

  it.each([
    { video_id: "lecture", summary: "  " },
    { video_id: "other", summary: "Một bản tóm tắt khác." },
    null,
  ])("rejects unusable summary responses", async (body) => {
    vi.stubGlobal("fetch", async () => Response.json(body));

    await expect(summarizeVideo({ video_id: "lecture" })).rejects.toThrow("Không thể tóm tắt video.");
  });

  it("returns a usable summary for the requested video", async () => {
    const result = { video_id: "lecture", summary: "Đồ thị gồm các đỉnh và các cạnh." };
    vi.stubGlobal("fetch", async () => Response.json(result));

    await expect(summarizeVideo({ video_id: "lecture" })).resolves.toEqual(result);
  });
});

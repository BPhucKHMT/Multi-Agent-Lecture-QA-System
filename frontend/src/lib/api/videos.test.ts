import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { summarizeVideo } from "./videos";

describe("summarizeVideo", () => {
  beforeEach(() => {
    vi.stubGlobal("localStorage", { getItem: () => null });
  });

  afterEach(() => vi.unstubAllGlobals());

  it.each([
    [422, "Invalid video ID."],
    [404, "Transcript not found for this video."],
    [503, "Summary service is temporarily unavailable. Please try again."],
  ])("shows a localized summary error for HTTP %i", async (status, message) => {
    vi.stubGlobal("fetch", async () => new Response(null, { status }));

    await expect(summarizeVideo({ video_id: "lecture" })).rejects.toThrow(message);
  });

  it.each([
    { video_id: "lecture", summary: "  " },
    { video_id: "other", summary: "Another summary." },
    null,
  ])("rejects unusable summary responses", async (body) => {
    vi.stubGlobal("fetch", async () => Response.json(body));

    await expect(summarizeVideo({ video_id: "lecture" })).rejects.toThrow("Unable to summarize the video.");
  });

  it("returns a usable summary for the requested video", async () => {
    const result = { video_id: "lecture", summary: "A graph consists of vertices and edges." };
    vi.stubGlobal("fetch", async () => Response.json(result));

    await expect(summarizeVideo({ video_id: "lecture" })).resolves.toEqual(result);
  });
});

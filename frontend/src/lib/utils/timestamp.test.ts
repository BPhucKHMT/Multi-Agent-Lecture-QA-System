import { describe, expect, it } from "vitest";
import { timestampToSeconds } from "./timestamp";

describe("timestampToSeconds", () => {
  it("converts HH:MM:SS to seconds", () => {
    expect(timestampToSeconds("01:02:03")).toBe(3723);
  });

  it("converts MM:SS to seconds", () => {
    expect(timestampToSeconds("02:03")).toBe(123);
  });

  it("distinguishes zero from a missing or malformed timestamp", () => {
    expect(timestampToSeconds("00:00:00")).toBe(0);
    expect(timestampToSeconds("")).toBeUndefined();
    expect(timestampToSeconds("00:")).toBeUndefined();
    expect(timestampToSeconds("not-a-time")).toBeUndefined();
  });
});

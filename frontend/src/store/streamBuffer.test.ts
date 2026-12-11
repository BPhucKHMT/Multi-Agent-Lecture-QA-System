import { afterEach, describe, expect, it, vi } from "vitest";
import { createStreamBuffer } from "./streamBuffer";

describe("createStreamBuffer", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("publishes one ordered batch per frame and cancels pending text at the end of a stream", () => {
    const frames = new Map<number, FrameRequestCallback>();
    let frameId = 0;
    const requestFrame = vi.fn((callback: FrameRequestCallback) => {
      frames.set(frameId, callback);
      return frameId++;
    });
    vi.stubGlobal("requestAnimationFrame", requestFrame);
    vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
    const advanceFrame = () => {
      const pending = [...frames.values()];
      frames.clear();
      pending.forEach((callback) => callback(0));
    };
    const publish = vi.fn();
    const buffer = createStreamBuffer(publish);

    buffer.append(" ");
    buffer.append("Xin");
    buffer.append(" chào");
    expect(requestFrame).toHaveBeenCalledTimes(1);
    expect(publish).not.toHaveBeenCalled();
    advanceFrame();
    expect(publish.mock.calls).toEqual([[" Xin chào"]]);

    buffer.append("!");
    advanceFrame();
    expect(publish.mock.calls).toEqual([[" Xin chào"], ["!"]]);

    buffer.append(" Đang chờ");
    buffer.cancel();
    expect(frames.size).toBe(0);
    advanceFrame();
    expect(publish).toHaveBeenCalledTimes(2);
  });
});

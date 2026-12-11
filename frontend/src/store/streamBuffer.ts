export function createStreamBuffer(publish: (text: string) => void) {
  let pending = "";
  let frame: number | undefined;

  return {
    append(token: string) {
      if (!token) return;
      pending += token;
      frame ??= requestAnimationFrame(() => {
        const text = pending;
        pending = "";
        frame = undefined;
        publish(text);
      });
    },
    cancel() {
      if (frame !== undefined) cancelAnimationFrame(frame);
      frame = undefined;
      pending = "";
    },
  };
}

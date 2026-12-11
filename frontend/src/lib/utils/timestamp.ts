export function timestampToSeconds(timestamp: string): number | undefined {
  if (typeof timestamp !== "string") return;
  const value = timestamp.trim();
  if (!/^(?:\d+:[0-5]?\d|\d+):[0-5]?\d$/.test(value)) return;

  const seconds = value.split(":").reduce((total, part) => total * 60 + Number(part), 0);
  return Number.isSafeInteger(seconds) ? seconds : undefined;
}

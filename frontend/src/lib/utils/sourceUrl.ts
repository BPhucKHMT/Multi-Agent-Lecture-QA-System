export function normalizeSourceUrl(value: string): string | undefined {
  const url = value.replace(/^[\t-\r ]+|[\t-\r ]+$/g, "");
  if (!url) return "";
  if (!/^https?:\/\/[^/]/i.test(url)
    || /[\\\x00-\x20\x7f-\x9f\u00a0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f\u3000\ufeff]/.test(url)) return;
  try {
    new URL(url);
    return url;
  } catch {
    return undefined;
  }
}

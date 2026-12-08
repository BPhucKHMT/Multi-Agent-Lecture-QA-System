const VISIBLE_WHITESPACE = /[\u0009-\u000d\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+/g;
const BIDI_CONTROLS = /[\u061c\u200e\u200f\u2066-\u2069]/g;

export function stripDirectionalOverrides(value: string): string {
  return value.replace(/[\u202a-\u202e]/g, "");
}

export function normalizeDisplayText(value: string): string {
  return stripDirectionalOverrides(value).replace(/[\u200b\u2060]/g, "").normalize("NFC")
    .replace(VISIBLE_WHITESPACE, " ").replace(/^ | $/g, "");
}

export function visibleText(value: string): string {
  return normalizeDisplayText(value.replace(BIDI_CONTROLS, ""));
}

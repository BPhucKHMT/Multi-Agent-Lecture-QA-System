const VISIBLE_CHARACTER = /[^\u0009-\u000d\u0020\u0085\u00a0\u061c\u1680\u2000-\u200f\u2028-\u202f\u205f\u2060\u2066-\u2069\u3000\ufeff]/;

export function stripDirectionalOverrides(value: string): string {
  return value.replace(/[\u202a-\u202e]/g, "");
}

export function hasVisibleText(value: string): boolean {
  return VISIBLE_CHARACTER.test(value);
}

export const authFieldHints = {
  username: "Username must be 3 to 50 characters long and contain only letters, numbers, and underscores.",
  email: "Enter a valid email address.",
  password: "Password must be at least 8 characters long.",
};

type ApiField = keyof typeof authFieldHints;

export type AuthFormErrors = {
  fields: Partial<Record<ApiField | "confirmPassword", string>>;
  message?: string;
};

export async function readAuthFormErrors(
  response: Response,
  fallback: string,
  allowedFields: readonly ApiField[],
): Promise<AuthFormErrors> {
  const payload = await response.json().catch(() => null);
  const detail: unknown = payload?.detail;
  const fields: AuthFormErrors["fields"] = {};

  if (typeof detail === "string" && detail.trim()) {
    return { fields, message: detail };
  }

  if (response.status !== 422 || !Array.isArray(detail) || !detail.length) {
    return { fields, message: fallback };
  }

  let message: string | undefined;
  for (const issue of detail) {
    const location: unknown = issue?.loc;
    const field = Array.isArray(location) && location.length === 2 && location[0] === "body"
      ? allowedFields.find((name) => name === location[1])
      : undefined;
    if (field) {
      fields[field] = authFieldHints[field];
    } else {
      message = fallback;
    }
  }

  return message ? { fields, message } : { fields };
}

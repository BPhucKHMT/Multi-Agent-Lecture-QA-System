export const authFieldHints = {
  username: "Tên người dùng phải có từ 3 đến 50 ký tự, chỉ gồm chữ cái, số và dấu gạch dưới.",
  email: "Nhập địa chỉ email hợp lệ.",
  password: "Mật khẩu phải có ít nhất 8 ký tự.",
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

import { describe, expect, it } from "vitest";
import { readAuthFormErrors } from "./authFormErrors";

const fallback = "Đăng ký thất bại. Vui lòng thử lại.";

describe("lỗi biểu mẫu tài khoản", () => {
  it("gắn lỗi 422 vào các trường đã biết mà không hiển thị dữ liệu gửi đi", async () => {
    const response = Response.json({
      detail: [
        { loc: ["body", "username"], msg: "Value error, Username không hợp lệ" },
        { loc: ["body", "password"], input: "synthetic-password" },
      ],
    }, { status: 422 });

    await expect(readAuthFormErrors(response, fallback, ["username", "email", "password"]))
      .resolves.toEqual({
        fields: {
          username: "Tên người dùng phải có từ 3 đến 50 ký tự, chỉ gồm chữ cái, số và dấu gạch dưới.",
          password: "Mật khẩu phải có ít nhất 8 ký tự.",
        },
      });
  });

  it("giữ lỗi cấp biểu mẫu khi phản hồi 422 còn lỗi không xác định được trường", async () => {
    const response = Response.json({
      detail: [{ loc: ["body", "email"] }, { loc: ["body", "unknown"] }, null],
    }, { status: 422 });

    await expect(readAuthFormErrors(response, fallback, ["email"]))
      .resolves.toEqual({ fields: { email: "Nhập địa chỉ email hợp lệ." }, message: fallback });
  });

  it("hiển thị lỗi trùng tài khoản dạng chuỗi ở cấp biểu mẫu", async () => {
    const response = Response.json({ detail: "Email đã được đăng ký" }, { status: 409 });

    await expect(readAuthFormErrors(response, fallback, ["email"]))
      .resolves.toEqual({ fields: {}, message: "Email đã được đăng ký" });
  });

  it("dùng thông báo thử lại nếu phản hồi không phải JSON", async () => {
    const response = new Response("<h1>Service unavailable</h1>", { status: 503 });

    await expect(readAuthFormErrors(response, fallback, ["email"]))
      .resolves.toEqual({ fields: {}, message: fallback });
  });
});

import { describe, expect, it } from "vitest";
import { readAuthFormErrors } from "./authFormErrors";

const fallback = "Registration failed. Please try again.";

describe("auth form errors", () => {
  it("maps 422 errors onto known fields without echoing submitted input", async () => {
    const response = Response.json({
      detail: [
        { loc: ["body", "username"], msg: "Value error, Invalid username" },
        { loc: ["body", "password"], input: "synthetic-password" },
      ],
    }, { status: 422 });

    await expect(readAuthFormErrors(response, fallback, ["username", "email", "password"]))
      .resolves.toEqual({
        fields: {
          username: "Username must be 3 to 50 characters long and contain only letters, numbers, and underscores.",
          password: "Password must be at least 8 characters long.",
        },
      });
  });

  it("keeps a form-level error when a 422 response includes an unrecognized field", async () => {
    const response = Response.json({
      detail: [{ loc: ["body", "email"] }, { loc: ["body", "unknown"] }, null],
    }, { status: 422 });

    await expect(readAuthFormErrors(response, fallback, ["email"]))
      .resolves.toEqual({ fields: { email: "Enter a valid email address." }, message: fallback });
  });

  it("displays duplicate-account string errors at the form level", async () => {
    const response = Response.json({ detail: "Email is already registered" }, { status: 409 });

    await expect(readAuthFormErrors(response, fallback, ["email"]))
      .resolves.toEqual({ fields: {}, message: "Email is already registered" });
  });

  it("uses the fallback message when the response is not JSON", async () => {
    const response = new Response("<h1>Service unavailable</h1>", { status: 503 });

    await expect(readAuthFormErrors(response, fallback, ["email"]))
      .resolves.toEqual({ fields: {}, message: fallback });
  });
});

import { useState, type FormEvent } from "react";
import { useNavigate, useLocation, Link } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";
import AuthLayout from "../app/layouts/AuthLayout";
import { useConversationStore } from "../store/conversationStore";
import { readAuthFormErrors, type AuthFormErrors } from "../lib/api/authFormErrors";
import { resolveApiUrl } from "../lib/api/client";

const loginFailure = "Đăng nhập thất bại. Vui lòng thử lại.";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errors, setErrors] = useState<AuthFormErrors>({ fields: {} });
  const [loading, setLoading] = useState(false);
  const errorMessage = errors.message ||
    (Object.keys(errors.fields).length ? "Vui lòng kiểm tra các trường được đánh dấu." : "");
  const navigate = useNavigate();
  const { login } = useConversationStore();
  const location = useLocation();

  // Nhận tin nhắn từ RegisterPage nếu có
  const successMessage = location.state?.message;

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (loading) return;
    setErrors({ fields: {} });
    setLoading(true);

    try {
      const response = await fetch(resolveApiUrl("/api/v1/auth/login"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          email,
          password,
        }),
      });

      if (!response.ok) {
        setErrors(await readAuthFormErrors(response, loginFailure, ["email"]));
        return;
      }

      const data = await response.json();

      // Sử dụng hàm login từ store để làm sạch state và tải dữ liệu mới
      await login(data.access_token, data.refresh_token);

      // Chuyển hướng sang Gateway
      navigate("/gateway");
    } catch {
      setErrors({ fields: {}, message: loginFailure });
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout>
      <h1 id="login-heading" className="mb-6 text-2xl font-bold tracking-tight sm:text-3xl">
        Đăng nhập
      </h1>

      {successMessage && (
        <div role="status" className="mb-5 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          {successMessage}
        </div>
      )}

      <form
        className="space-y-5"
        aria-labelledby="login-heading"
        aria-describedby={errorMessage ? "login-error" : undefined}
        onSubmit={onSubmit}
      >
        <div>
          <label htmlFor="login-email" className="mb-1.5 block text-sm font-semibold text-slate-900">Email đăng nhập</label>
          <input
            id="login-email"
            name="email"
            type="email"
            required
            autoComplete="username"
            aria-invalid={errors.fields.email ? true : undefined}
            aria-describedby={errors.fields.email ? "login-email-error" : undefined}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            className="puq-field w-full"
            placeholder="name@example.com"
          />
          {errors.fields.email && (
            <p id="login-email-error" className="mt-1 text-sm text-red-700">{errors.fields.email}</p>
          )}
        </div>

        <div>
          <label htmlFor="login-password" className="mb-1.5 block text-sm font-semibold text-slate-900">Mật khẩu</label>
          <span className="relative block">
            <input
              id="login-password"
              name="password"
              type={showPassword ? "text" : "password"}
              required
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className="puq-field w-full pr-12"
              placeholder="••••••••"
            />
            <button
              type="button"
              aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
              aria-controls="login-password"
              onClick={() => setShowPassword((current) => !current)}
              className="absolute inset-y-0 right-0 grid w-11 place-items-center rounded-md text-slate-600 hover:bg-slate-50 focus-visible:-outline-offset-2"
            >
              {showPassword ? <EyeOff aria-hidden="true" size={18} /> : <Eye aria-hidden="true" size={18} />}
            </button>
          </span>
        </div>

        <div>
          <button
            type="submit"
            aria-disabled={loading}
            className="puq-button puq-button-primary w-full aria-disabled:cursor-wait aria-disabled:opacity-70"
          >
            {loading ? "Đang xác thực..." : "Đăng nhập"}
          </button>
          <div id="login-error" role="alert">
            {errorMessage && <p className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{errorMessage}</p>}
          </div>
        </div>
      </form>

      <p className="mt-6 border-t border-slate-200 pt-4 text-sm leading-6 text-slate-600">
        Chưa có tài khoản? <Link to="/register" className="font-semibold text-teal-800 underline underline-offset-4 hover:text-teal-950">Đăng ký</Link>
      </p>
    </AuthLayout>
  );
}

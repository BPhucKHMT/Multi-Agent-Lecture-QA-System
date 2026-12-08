import { useState, type FormEvent } from "react";
import { useNavigate, useLocation, Link } from "react-router-dom";
import { ShieldIcon, MailIcon, LockIcon, EyeIcon, SparkIcon } from "../components/shared/Icons";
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
    <div lang="vi" className="relative min-h-screen text-slate-800 font-['Inter',sans-serif]">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_left_top,rgba(13,148,136,0.06),transparent_42%),radial-gradient(circle_at_right_top,rgba(15,23,42,0.04),transparent_40%),radial-gradient(circle_at_right_bottom,rgba(16,185,129,0.04),transparent_40%),radial-gradient(circle_at_left_bottom,rgba(15,23,42,0.05),transparent_44%)]" />

      <header className="relative z-10 border-b border-slate-200/90 bg-white/80 px-4 py-4 backdrop-blur-sm sm:px-6">
        <div className="mx-auto flex w-full max-w-[1280px] items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-teal-600">
              <SparkIcon />
            </div>
            <span className="font-['Plus_Jakarta_Sans',sans-serif] text-xl font-bold tracking-[-0.02em] text-slate-900">
              PUQ Chatbot
            </span>
          </div>
        </div>
      </header>

      <main className="relative z-10 mx-auto flex min-h-[calc(100vh-165px)] w-full max-w-[1280px] items-center justify-center px-4 py-10 sm:px-6 sm:py-16">
        <div className="w-full max-w-[480px]">
          <div className="rounded-xl border border-[rgba(193,198,215,0.35)] bg-white p-6 shadow-[0_20px_25px_-5px_rgba(15,23,42,0.04),0_8px_10px_-6px_rgba(15,23,42,0.04)] sm:p-10">
            <div className="mb-8 flex flex-col items-center text-center">
              <div className="mb-4 grid h-16 w-16 place-items-center rounded-xl bg-teal-50 border border-teal-100 text-teal-600">
                <ShieldIcon />
              </div>
              <h1 id="login-heading" className="font-['Plus_Jakarta_Sans',sans-serif] text-4xl font-extrabold tracking-[-0.03em] text-[#181c23]">
                Chào mừng trở lại
              </h1>
              <p className="mt-2 text-base text-[#414754]">Tiếp tục hành trình học tập thông minh của bạn</p>
            </div>

            {successMessage && (
              <div className="mb-6 p-4 rounded-lg bg-green-50 border border-green-200 text-green-700 text-sm font-medium">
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
                <label htmlFor="login-email" className="mb-1.5 block text-sm font-semibold text-[#181c23]">Email đăng nhập</label>
                <span className="relative block">
                  <span className="pointer-events-none absolute inset-y-0 left-3 grid place-items-center">
                    <MailIcon />
                  </span>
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
                    className="w-full rounded-lg border border-[#c1c6d7] bg-white py-3 pl-10 pr-3 text-base outline-none transition placeholder:text-[#c1c6d7] aria-[invalid=true]:border-red-700 focus:border-slate-800 focus:ring-1 focus:ring-slate-800"
                    placeholder="name@example.com"
                  />
                </span>
                {errors.fields.email && (
                  <p id="login-email-error" className="mt-1 text-sm text-red-700">{errors.fields.email}</p>
                )}
              </div>

              <div>
                <label htmlFor="login-password" className="mb-1.5 block text-sm font-semibold text-[#181c23]">Mật khẩu</label>
                <span className="relative block">
                  <span className="pointer-events-none absolute inset-y-0 left-3 grid place-items-center">
                    <LockIcon />
                  </span>
                  <input
                    id="login-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    required
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    className="w-full rounded-lg border border-[#c1c6d7] bg-white py-3 pl-10 pr-10 text-base outline-none transition placeholder:text-[#c1c6d7] focus:border-slate-800 focus:ring-1 focus:ring-slate-800"
                    placeholder="••••••••"
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
                    aria-controls="login-password"
                    onClick={() => setShowPassword((current) => !current)}
                    className="absolute inset-y-0 right-1 grid w-8 place-items-center rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
                  >
                    <EyeIcon />
                  </button>
                </span>
              </div>

              <div>
                <button
                  type="submit"
                  aria-disabled={loading}
                  className="w-full rounded-lg bg-slate-900 py-3.5 text-lg font-bold text-white shadow-md shadow-slate-900/10 transition hover:bg-slate-800 aria-disabled:opacity-70"
                >
                  {loading ? "Đang xác thực..." : "Đăng nhập"}
                </button>
                <div id="login-error" role="alert">
                  {errorMessage && <p className="mt-2 text-sm font-medium text-red-700">{errorMessage}</p>}
                </div>
              </div>
            </form>

            <p className="mt-7 text-center text-sm text-[#414754]">
              Chưa có tài khoản? <Link to="/register" className="font-bold text-teal-600 hover:text-teal-700 hover:underline">Tham gia ngay hôm nay</Link>
            </p>
          </div>
        </div>
      </main>

      <footer className="relative z-10 border-t border-slate-200 bg-[#f8fafc] px-4 py-8 sm:px-6">
        <div className="mx-auto flex w-full max-w-[1280px] flex-col items-center justify-between gap-5 text-sm sm:flex-row">
          <p className="font-bold text-teal-600">Cognitive Luminary</p>
          <p className="text-[#64748b]">© 2024 PUQ Chatbot. Bảo lưu mọi quyền.</p>
        </div>
      </footer>
    </div>
  );
}

import { useState, type FormEvent } from "react";
import { useNavigate, Link } from "react-router-dom";
import { MailIcon, LockIcon, EyeIcon, SparkIcon, UserIcon } from "../components/shared/Icons";
import { authFieldHints, readAuthFormErrors, type AuthFormErrors } from "../lib/api/authFormErrors";
import { resolveApiUrl } from "../lib/api/client";

const registrationFailure = "Đăng ký thất bại. Vui lòng thử lại.";

export default function RegisterPage() {
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errors, setErrors] = useState<AuthFormErrors>({ fields: {} });
  const [loading, setLoading] = useState(false);
  const errorMessage = errors.message ||
    (Object.keys(errors.fields).length ? "Vui lòng kiểm tra các trường được đánh dấu." : "");
  const navigate = useNavigate();

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (loading) return;
    setErrors({ fields: {} });

    if (password !== confirmPassword) {
      setErrors({ fields: { confirmPassword: "Nhập lại mật khẩu trùng với mật khẩu đã chọn." } });
      return;
    }

    setLoading(true);
    try {
      const response = await fetch(resolveApiUrl("/api/v1/auth/register"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          email,
          username,
          password,
        }),
      });

      if (!response.ok) {
        setErrors(await readAuthFormErrors(response, registrationFailure, ["username", "email", "password"]));
        return;
      }

      await response.json();

      // Đăng ký thành công, chuyển hướng về trang login
      navigate("/login", { state: { message: "Đăng ký thành công! Vui lòng đăng nhập." } });
    } catch {
      setErrors({ fields: {}, message: registrationFailure });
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
          <Link to="/login" className="text-sm font-medium text-slate-600 transition hover:text-slate-800">
            Quay lại Đăng nhập
          </Link>
        </div>
      </header>

      <main className="relative z-10 mx-auto flex min-h-[calc(100vh-165px)] w-full max-w-[1280px] items-center justify-center px-4 py-10 sm:px-6 sm:py-16">
        <div className="w-full max-w-[480px]">
          <div className="rounded-xl border border-[rgba(193,198,215,0.35)] bg-white p-6 shadow-[0_20px_25px_-5px_rgba(15,23,42,0.04),0_8px_10px_-6px_rgba(15,23,42,0.04)] sm:p-10">
            <div className="mb-8 flex flex-col items-center text-center">
              <div className="mb-4 grid h-16 w-16 place-items-center rounded-xl bg-teal-50 border border-teal-100 text-teal-600">
                <UserIcon />
              </div>
              <h1 id="register-heading" className="font-['Plus_Jakarta_Sans',sans-serif] text-3xl font-extrabold tracking-[-0.03em] text-[#181c23]">
                Tạo tài khoản mới
              </h1>
              <p className="mt-2 text-base text-[#414754]">Bắt đầu trải nghiệm học tập AI cá nhân hóa</p>
            </div>

            <form
              className="space-y-4"
              aria-labelledby="register-heading"
              aria-describedby={errorMessage ? "register-error" : undefined}
              onSubmit={onSubmit}
            >
              <div>
                <label htmlFor="register-username" className="mb-1.5 block text-sm font-semibold text-[#181c23]">Tên người dùng</label>
                <span className="relative block">
                  <span className="pointer-events-none absolute inset-y-0 left-3 grid place-items-center">
                    <UserIcon size={18} />
                  </span>
                  <input
                    id="register-username"
                    name="username"
                    type="text"
                    required
                    autoComplete="username"
                    aria-invalid={errors.fields.username ? true : undefined}
                    aria-describedby={errors.fields.username ? "register-username-error" : "register-username-hint"}
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="w-full rounded-lg border border-[#c1c6d7] bg-white py-2.5 pl-10 pr-3 text-base outline-none transition placeholder:text-[#c1c6d7] aria-[invalid=true]:border-red-700 focus:border-slate-800 focus:ring-1 focus:ring-slate-800"
                    placeholder="example_user"
                  />
                </span>
                {errors.fields.username ? (
                  <p id="register-username-error" className="mt-1 text-sm text-red-700">{errors.fields.username}</p>
                ) : (
                  <p id="register-username-hint" className="mt-1 text-sm text-slate-600">{authFieldHints.username}</p>
                )}
              </div>

              <div>
                <label htmlFor="register-email" className="mb-1.5 block text-sm font-semibold text-[#181c23]">Email</label>
                <span className="relative block">
                  <span className="pointer-events-none absolute inset-y-0 left-3 grid place-items-center">
                    <MailIcon />
                  </span>
                  <input
                    id="register-email"
                    name="email"
                    type="email"
                    required
                    autoComplete="email"
                    aria-invalid={errors.fields.email ? true : undefined}
                    aria-describedby={errors.fields.email ? "register-email-error" : undefined}
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="w-full rounded-lg border border-[#c1c6d7] bg-white py-2.5 pl-10 pr-3 text-base outline-none transition placeholder:text-[#c1c6d7] aria-[invalid=true]:border-red-700 focus:border-slate-800 focus:ring-1 focus:ring-slate-800"
                    placeholder="name@example.com"
                  />
                </span>
                {errors.fields.email && (
                  <p id="register-email-error" className="mt-1 text-sm text-red-700">{errors.fields.email}</p>
                )}
              </div>

              <div>
                <label htmlFor="register-password" className="mb-1.5 block text-sm font-semibold text-[#181c23]">Mật khẩu</label>
                <span className="relative block">
                  <span className="pointer-events-none absolute inset-y-0 left-3 grid place-items-center">
                    <LockIcon />
                  </span>
                  <input
                    id="register-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    required
                    autoComplete="new-password"
                    minLength={8}
                    aria-invalid={errors.fields.password ? true : undefined}
                    aria-describedby={errors.fields.password ? "register-password-error" : "register-password-hint"}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-lg border border-[#c1c6d7] bg-white py-2.5 pl-10 pr-10 text-base outline-none transition placeholder:text-[#c1c6d7] aria-[invalid=true]:border-red-700 focus:border-slate-800 focus:ring-1 focus:ring-slate-800"
                    placeholder="••••••••"
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
                    aria-controls="register-password register-confirmPassword"
                    onClick={() => setShowPassword((current) => !current)}
                    className="absolute inset-y-0 right-1 grid w-8 place-items-center rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
                  >
                    <EyeIcon />
                  </button>
                </span>
                {errors.fields.password ? (
                  <p id="register-password-error" className="mt-1 text-sm text-red-700">{errors.fields.password}</p>
                ) : (
                  <p id="register-password-hint" className="mt-1 text-sm text-slate-600">{authFieldHints.password}</p>
                )}
              </div>

              <div>
                <label htmlFor="register-confirmPassword" className="mb-1.5 block text-sm font-semibold text-[#181c23]">Xác nhận mật khẩu</label>
                <span className="relative block">
                  <span className="pointer-events-none absolute inset-y-0 left-3 grid place-items-center">
                    <LockIcon />
                  </span>
                  <input
                    id="register-confirmPassword"
                    name="confirmPassword"
                    type={showPassword ? "text" : "password"}
                    required
                    autoComplete="new-password"
                    aria-invalid={errors.fields.confirmPassword ? true : undefined}
                    aria-describedby={errors.fields.confirmPassword ? "register-confirmPassword-error" : undefined}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    className="w-full rounded-lg border border-[#c1c6d7] bg-white py-2.5 pl-10 pr-3 text-base outline-none transition placeholder:text-[#c1c6d7] aria-[invalid=true]:border-red-700 focus:border-slate-800 focus:ring-1 focus:ring-slate-800"
                    placeholder="••••••••"
                  />
                </span>
                {errors.fields.confirmPassword && (
                  <p id="register-confirmPassword-error" className="mt-1 text-sm text-red-700">{errors.fields.confirmPassword}</p>
                )}
              </div>

              <div>
                <button
                  type="submit"
                  aria-disabled={loading}
                  className="w-full mt-4 rounded-lg bg-slate-900 py-3 text-lg font-bold text-white shadow-md shadow-slate-900/10 transition hover:bg-slate-800 aria-disabled:opacity-70"
                >
                  {loading ? "Đang đăng ký..." : "Đăng ký"}
                </button>
                <div id="register-error" role="alert">
                  {errorMessage && <p className="mt-2 text-sm font-medium text-red-700">{errorMessage}</p>}
                </div>
              </div>
            </form>

            <p className="mt-7 text-center text-sm text-[#414754]">
              Đã có tài khoản? <Link to="/login" className="font-bold text-teal-600 hover:text-teal-700 hover:underline">Đăng nhập ngay</Link>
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

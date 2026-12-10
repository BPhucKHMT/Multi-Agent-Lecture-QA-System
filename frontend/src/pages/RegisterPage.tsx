import { useState, type FormEvent } from "react";
import { useNavigate, Link } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";
import AuthLayout from "../app/layouts/AuthLayout";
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
    <AuthLayout>
      <h1 id="register-heading" className="mb-6 text-2xl font-bold tracking-tight sm:text-3xl">
        Tạo tài khoản mới
      </h1>

      <form
        className="space-y-4"
        aria-labelledby="register-heading"
        aria-describedby={errorMessage ? "register-error" : undefined}
        onSubmit={onSubmit}
      >
        <div>
          <label htmlFor="register-username" className="mb-1.5 block text-sm font-semibold text-slate-900">Tên người dùng</label>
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
            className="puq-field w-full"
            placeholder="example_user"
          />
          {errors.fields.username ? (
            <p id="register-username-error" className="mt-1 text-sm text-red-700">{errors.fields.username}</p>
          ) : (
            <p id="register-username-hint" className="mt-1 text-sm text-slate-600">{authFieldHints.username}</p>
          )}
        </div>

        <div>
          <label htmlFor="register-email" className="mb-1.5 block text-sm font-semibold text-slate-900">Email</label>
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
            className="puq-field w-full"
            placeholder="name@example.com"
          />
          {errors.fields.email && (
            <p id="register-email-error" className="mt-1 text-sm text-red-700">{errors.fields.email}</p>
          )}
        </div>

        <div>
          <label htmlFor="register-password" className="mb-1.5 block text-sm font-semibold text-slate-900">Mật khẩu</label>
          <span className="relative block">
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
              className="puq-field w-full pr-12"
              placeholder="••••••••"
            />
            <button
              type="button"
              aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
              aria-controls="register-password register-confirmPassword"
              onClick={() => setShowPassword((current) => !current)}
              className="absolute inset-y-0 right-0 grid w-11 place-items-center rounded-md text-slate-600 hover:bg-slate-50 focus-visible:-outline-offset-2"
            >
              {showPassword ? <EyeOff aria-hidden="true" size={18} /> : <Eye aria-hidden="true" size={18} />}
            </button>
          </span>
          {errors.fields.password ? (
            <p id="register-password-error" className="mt-1 text-sm text-red-700">{errors.fields.password}</p>
          ) : (
            <p id="register-password-hint" className="mt-1 text-sm text-slate-600">{authFieldHints.password}</p>
          )}
        </div>

        <div>
          <label htmlFor="register-confirmPassword" className="mb-1.5 block text-sm font-semibold text-slate-900">Xác nhận mật khẩu</label>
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
            className="puq-field w-full"
            placeholder="••••••••"
          />
          {errors.fields.confirmPassword && (
            <p id="register-confirmPassword-error" className="mt-1 text-sm text-red-700">{errors.fields.confirmPassword}</p>
          )}
        </div>

        <div>
          <button
            type="submit"
            aria-disabled={loading}
            className="puq-button puq-button-primary w-full aria-disabled:cursor-wait aria-disabled:opacity-70"
          >
            {loading ? "Đang đăng ký..." : "Đăng ký"}
          </button>
          <div id="register-error" role="alert">
            {errorMessage && <p className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{errorMessage}</p>}
          </div>
        </div>
      </form>

      <p className="mt-6 border-t border-slate-200 pt-4 text-sm leading-6 text-slate-600">
        Đã có tài khoản? <Link to="/login" className="font-semibold text-teal-800 underline underline-offset-4 hover:text-teal-950">Đăng nhập ngay</Link>
      </p>
    </AuthLayout>
  );
}

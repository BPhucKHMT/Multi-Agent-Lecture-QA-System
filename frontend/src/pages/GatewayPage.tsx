import { ArrowRight, BookOpen, FileText, MessagesSquare } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { useConversationStore } from "../store/conversationStore";

const sections = [
  {
    title: "Chatspace",
    description: "Đặt câu hỏi và thảo luận về nội dung bài giảng.",
    action: "Mở Chatspace",
    to: "/workspace/chatspace",
    icon: MessagesSquare,
  },
  {
    title: "Trung tâm tóm tắt",
    description: "Tìm video bài giảng và tạo bản tóm tắt để ôn tập.",
    action: "Tìm bài giảng",
    to: "/workspace/summaryhub",
    icon: FileText,
  },
];

export default function GatewayPage() {
  const navigate = useNavigate();
  const { logout } = useConversationStore();

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="min-h-dvh">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex min-h-16 max-w-5xl items-center justify-between gap-3 px-4 sm:px-8">
          <p className="flex items-center gap-2.5 font-bold text-slate-900">
            <BookOpen aria-hidden="true" className="h-5 w-5 shrink-0 text-teal-800" />
            PUQ Chatbot
          </p>
          <button type="button" onClick={handleLogout} className="puq-button shrink-0">
            Đăng xuất
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-10 sm:px-8 sm:py-20">
        <h1 className="mb-7 text-3xl font-bold tracking-tight sm:mb-10 sm:text-4xl">
          Không gian học tập
        </h1>
        <nav aria-label="Không gian học tập">
          <ul className="divide-y divide-slate-200 border-y border-slate-200">
            {sections.map(({ title, description, action, to, icon: Icon }) => (
              <li key={to}>
                <Link
                  to={to}
                  className="group grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-3 px-1 py-5 transition-colors hover:bg-white focus-visible:-outline-offset-2 sm:items-center sm:gap-x-5 sm:px-4 sm:py-6"
                >
                  <Icon aria-hidden="true" className="mt-1 h-5 w-5 text-teal-800 sm:mt-0" />
                  <div>
                    <h2 className="text-lg font-bold tracking-tight">{title}</h2>
                    <p className="mt-1 max-w-prose text-sm leading-6 text-slate-600">{description}</p>
                  </div>
                  <span className="mt-1.5 flex items-center gap-2 text-sm font-semibold text-teal-800 sm:mt-0">
                    <span className="hidden group-hover:underline sm:inline">{action}</span>
                    <ArrowRight aria-hidden="true" className="h-4 w-4" />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </main>
    </div>
  );
}

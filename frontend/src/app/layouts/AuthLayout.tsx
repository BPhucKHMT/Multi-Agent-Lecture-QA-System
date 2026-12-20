import type { ReactNode } from "react";
import { BookOpen } from "lucide-react";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-slate-200 bg-white">
        <p className="mx-auto flex min-h-16 max-w-5xl items-center gap-2.5 px-4 font-bold sm:px-8">
          <BookOpen aria-hidden="true" className="h-5 w-5 text-teal-800" />
          PUQ Chatbot
        </p>
      </header>

      <main className="mx-auto flex w-full max-w-md flex-1 items-start px-4 py-8 sm:items-center sm:py-12">
        <div className="w-full rounded-xl border border-slate-200 bg-white p-5 sm:p-8">
          {children}
        </div>
      </main>

      <footer className="px-4 pb-6 text-center text-xs leading-5 text-slate-600">
        © 2024 PUQ Chatbot. All rights reserved.
      </footer>
    </div>
  );
}

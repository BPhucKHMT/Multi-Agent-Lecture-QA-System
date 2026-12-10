import { useRef } from "react";
import { BookOpen, FileText, MessagesSquare, Plus, Trash2, X } from "lucide-react";
import type { AppSection } from "../../types/app";

type HistoryItem = {
  id: string;
  title: string;
  subtitle: string;
};

type ConversationSidebarProps = {
  activeSection: AppSection;
  onChangeSection: (section: AppSection) => void;
  conversationId: string;
  historyItems: HistoryItem[];
  onNewConversation: () => void;
  onSelectConversation: (id: string) => void;
  onDeleteConversation: (id: string) => Promise<boolean>;
  deletingSessionId: string | null;
  isCurrentConversationBusy: boolean;
  deleteError: string | null;
  onClose?: () => void;
};

const destinations = [
  { section: "chatspace", label: "Chatspace", icon: MessagesSquare },
  { section: "summaryhub", label: "Trung tâm tóm tắt", icon: FileText },
] as const;

export default function ConversationSidebar({
  activeSection,
  onChangeSection,
  conversationId,
  historyItems,
  onNewConversation,
  onSelectConversation,
  onDeleteConversation,
  deletingSessionId,
  isCurrentConversationBusy,
  deleteError,
  onClose,
}: ConversationSidebarProps) {
  const newConversationRef = useRef<HTMLButtonElement>(null);

  return (
    <aside className="flex h-full w-full flex-col border-r border-slate-200 bg-slate-50">
      <div className="flex h-16 shrink-0 items-center gap-2.5 border-b border-slate-200 px-4">
        <BookOpen aria-hidden="true" className="h-5 w-5 shrink-0 text-teal-800" />
        <p className="text-sm font-bold">Không gian PUQ</p>
        {onClose && (
          <button
            type="button"
            aria-label="Đóng điều hướng"
            onClick={onClose}
            className="ml-auto grid h-11 w-11 shrink-0 place-items-center rounded-md text-slate-600 hover:bg-slate-200"
          >
            <X aria-hidden="true" className="h-5 w-5" />
          </button>
        )}
      </div>

      <nav aria-label="Chức năng học tập" className="space-y-1 px-3 py-4">
        {destinations.map(({ section, label, icon: Icon }) => (
          <button
            key={section}
            type="button"
            aria-current={activeSection === section ? "page" : undefined}
            onClick={() => onChangeSection(section)}
            className="flex min-h-11 w-full items-center gap-3 rounded-md px-3 text-left text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-200/70 aria-[current=page]:bg-teal-100 aria-[current=page]:text-teal-950"
          >
            <Icon aria-hidden="true" className="h-4 w-4 shrink-0" />
            {label}
          </button>
        ))}
      </nav>

      <section aria-labelledby="chat-history-heading" className="flex min-h-0 flex-1 flex-col border-t border-slate-200 px-3 pt-4">
        <h2 id="chat-history-heading" className="mb-2 px-3 text-xs font-semibold text-slate-600">
          Lịch sử chat
        </h2>
        {deleteError && <p role="alert" className="mb-2 px-3 text-sm text-red-800">{deleteError}</p>}
        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pb-2">
          {historyItems.length === 0 ? (
            <p className="px-3 py-2 text-sm leading-6 text-slate-600">
              Chưa có lịch sử trò chuyện.
            </p>
          ) : (
            historyItems.map((item) => {
              const isCurrent = conversationId === item.id;
              const deleteDisabled = deletingSessionId !== null || (isCurrent && isCurrentConversationBusy);
              return (
                <div
                  key={item.id}
                  className={`flex items-center rounded-md transition-colors ${isCurrent ? "bg-slate-200/70" : "hover:bg-slate-200/70"}`}
                >
                  <button
                    type="button"
                    aria-current={isCurrent ? "true" : undefined}
                    disabled={deletingSessionId === item.id}
                    onClick={() => onSelectConversation(item.id)}
                    className="min-w-0 flex-1 rounded-md py-2.5 pl-3 pr-1 text-left focus-visible:-outline-offset-2"
                  >
                    <span className="block truncate text-sm font-medium text-slate-800">{item.title}</span>
                    <span className="mt-1 block text-xs tabular-nums text-slate-600">{item.subtitle}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={`Xóa hội thoại ${item.title}`}
                    aria-disabled={deleteDisabled || undefined}
                    onClick={async (event) => {
                      if (deleteDisabled || !window.confirm(`Xóa hội thoại “${item.title}” và toàn bộ tin nhắn?`)) return;
                      const button = event.currentTarget;
                      if (await onDeleteConversation(item.id) && document.activeElement === button) {
                        newConversationRef.current?.focus();
                      }
                    }}
                    className="mr-1 grid h-11 w-11 shrink-0 place-items-center rounded-md text-slate-600 hover:bg-red-50 hover:text-red-700 focus-visible:-outline-offset-2 aria-disabled:cursor-not-allowed aria-disabled:opacity-40"
                  >
                    <Trash2 aria-hidden="true" className="h-4 w-4" />
                  </button>
                </div>
              );
            })
          )}
        </div>
      </section>

      <div className="border-t border-slate-200 p-3">
        <button ref={newConversationRef} type="button" onClick={onNewConversation} className="puq-button w-full">
          <Plus aria-hidden="true" className="h-4 w-4" />
          Hội thoại mới
        </button>
      </div>
    </aside>
  );
}

import React, { useState, useMemo, useEffect } from "react";
import { Sparkles, Loader2, Video } from "lucide-react";
import { useParams, useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import ChatInput from "../components/chat/ChatInput";
import MessageList from "../components/chat/MessageList";
import ConversationSidebar from "../components/sidebar/ConversationSidebar";
import { useConversationStore } from "../store/conversationStore";
import { getVideos, summarizeVideo } from "../lib/api/videos";
import type { VideoItem } from "../types/api";
import type { AppSection, DiscussionContext } from "../types/app";

const SummaryLoading = () => (
  <div className="space-y-6 p-2 animate-in fade-in duration-700">
    <div className="flex items-center gap-4">
      <div className="relative flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-slate-900 text-white shadow-md shadow-slate-900/10">
        <Sparkles className="h-5 w-5 text-teal-400 animate-pulse" />
        <div className="absolute -right-1 -top-1 h-3 w-3 rounded-full bg-emerald-500 border-2 border-white animate-pulse" />
      </div>
      <div className="flex-1 space-y-2">
        <div className="h-4 w-32 animate-pulse rounded-full bg-slate-200" />
        <div className="flex items-center gap-2">
          <Loader2 className="h-3 w-3 animate-spin text-teal-600" />
          <div className="h-3 w-full max-w-48 animate-pulse rounded-full bg-slate-100" />
        </div>
      </div>
    </div>
    <div className="space-y-4 sm:pl-16">
      <div className="h-3 w-full animate-pulse rounded-full bg-slate-100/80" />
      <div className="h-3 w-[92%] animate-pulse rounded-full bg-slate-100/80 [animation-delay:0.2s]" />
      <div className="h-3 w-[96%] animate-pulse rounded-full bg-slate-100/80 [animation-delay:0.4s]" />
      <div className="h-3 w-[40%] animate-pulse rounded-full bg-slate-100/80 [animation-delay:0.6s]" />
    </div>
  </div>
);

function SummaryHubPanel({
  onDiscussInChat,
}: {
  onDiscussInChat: (context: DiscussionContext) => void;
}) {
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [isLoadingVideos, setIsLoadingVideos] = useState(true);
  const [videoError, setVideoError] = useState<string | null>(null);
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [searchText, setSearchText] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize] = useState(12);
  const [totalVideos, setTotalVideos] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  const [isSummarizing, setIsSummarizing] = useState(false);
  const [summaryOutcome, setSummaryOutcome] = useState<{
    videoId: string;
    text?: string;
    error?: string;
  } | null>(null);

  useEffect(() => {
    let mounted = true;
    setIsLoadingVideos(true);
    setVideoError(null);

    getVideos({ query: appliedSearch, page, pageSize })
      .then((response) => {
        if (!mounted) return;
        setVideos(response.videos);
        setTotalVideos(response.total);
        setTotalPages(response.total_pages);
        setSelectedVideoId((current) => current ?? response.videos[0]?.id ?? null);
      })
      .catch((error: unknown) => {
        if (!mounted) return;
        setVideoError(error instanceof Error ? error.message : "Không tải được danh sách video.");
      })
      .finally(() => {
        if (mounted) setIsLoadingVideos(false);
      });

    return () => {
      mounted = false;
    };
  }, [appliedSearch, page, pageSize, catalogAttempt]);

  const selectedVideo = useMemo(
    () => videos.find((video) => video.id === selectedVideoId) ?? videos[0] ?? null,
    [videos, selectedVideoId],
  );

  const canGoPrevious = page > 1;
  const canGoNext = totalPages > 0 && page < totalPages;

  const applySearch = () => {
    setPage(1);
    setAppliedSearch(searchText.trim());
  };

  useEffect(() => {
    const timeoutId = window.setTimeout(() => {
      setPage(1);
      setAppliedSearch(searchText.trim());
    }, 250);
    return () => window.clearTimeout(timeoutId);
  }, [searchText]);

  useEffect(() => {
    setSummaryOutcome(null);
  }, [selectedVideo?.id]);

  const handleSummarize = async () => {
    if (!selectedVideo) return;
    if (!selectedVideo.video_id?.trim()) {
      setSummaryOutcome({ videoId: selectedVideo.id, error: "Video này chưa có mã để tóm tắt." });
      return;
    }

    setIsSummarizing(true);
    setSummaryOutcome(null);
    try {
      const result = await summarizeVideo({ video_id: selectedVideo.video_id });
      setSummaryOutcome({ videoId: selectedVideo.id, text: result.summary });
    } catch (error: unknown) {
      setSummaryOutcome({
        videoId: selectedVideo.id,
        error: error instanceof Error ? error.message : "Không thể tóm tắt video.",
      });
    } finally {
      setIsSummarizing(false);
    }
  };

  const currentSummary = summaryOutcome?.videoId === selectedVideo?.id ? summaryOutcome : null;
  const summaryText = currentSummary?.text;
  const summaryError = currentSummary?.error;
  const canDiscussInChat = !isSummarizing && Boolean(summaryText);

  return (
    <div className="puq-split flex flex-col gap-4 summary-split:h-full summary-split:flex-row">
      <aside
        aria-labelledby="summaryhub-catalog"
        className="puq-pane flex min-w-0 flex-col rounded-xl bg-white p-4 summary-split:order-last summary-split:w-[clamp(18rem,33%,23rem)] summary-split:shrink-0"
      >
        <h3 id="summaryhub-catalog" className="text-sm font-semibold text-slate-900">Danh sách video</h3>
        <label htmlFor="summaryhub-search" className="mb-1 mt-3 text-sm font-medium text-slate-700">
          Tìm video
        </label>
        <div className="flex gap-2">
          <input
            id="summaryhub-search"
            name="query"
            type="search"
            autoComplete="off"
            value={searchText}
            onChange={(event) => setSearchText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                applySearch();
              }
            }}
            className="min-h-11 min-w-0 flex-1 rounded-xl border border-slate-300 bg-slate-50/50 px-3 text-base text-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 sm:text-sm"
          />
          <button
            type="button"
            onClick={applySearch}
            className="min-h-11 shrink-0 rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            Tìm
          </button>
        </div>

        <div className="mt-2 flex flex-wrap items-center justify-between gap-x-2">
          <p role="status" className="text-xs text-slate-600">
            {isLoadingVideos ? "Đang tải danh sách video…" : !videoError && `Tổng: ${totalVideos} video`}
          </p>
          {selectedVideo && (
            <a href="#summaryhub-selection" className="inline-flex min-h-11 items-center rounded text-xs font-semibold text-teal-800 underline underline-offset-2 hover:text-teal-950 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 summary-split:hidden">
              Đến video đang chọn
            </a>
          )}
        </div>

        <div className="mt-3 space-y-2.5 summary-split:min-h-0 summary-split:flex-1 summary-split:overflow-y-auto summary-split:p-1">
          {isLoadingVideos ? (
            <div aria-hidden="true" className="space-y-2">
              {Array.from({ length: 6 }).map((_, idx) => (
                <div key={idx} className="rounded-xl border border-slate-200 p-2.5">
                  <div className="flex items-start gap-3">
                    <div className="puq-skeleton h-12 w-20 rounded-md bg-slate-100" />
                    <div className="min-w-0 flex-1 space-y-2">
                      <div className="puq-skeleton h-3 w-full rounded bg-slate-100" />
                      <div className="puq-skeleton h-3 w-2/3 rounded bg-slate-100" />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : null}
          {videoError ? (
            <div className="rounded-xl border border-red-200 bg-red-50 p-3">
              <p role="alert" className="break-words text-sm text-red-700">{videoError}</p>
              <button
                type="button"
                onClick={() => setCatalogAttempt((attempt) => attempt + 1)}
                className="mt-2 min-h-11 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-sm font-semibold text-red-800 hover:bg-red-100"
              >
                Thử lại
              </button>
            </div>
          ) : null}
          {!isLoadingVideos && !videoError && videos.length === 0 ? (
            <p role="status" className="text-sm text-slate-600">Không tìm thấy video phù hợp.</p>
          ) : null}

          {videos.map((video) => {
            const isActive = selectedVideo?.id === video.id;
            return (
              <button
                key={video.id}
                type="button"
                aria-pressed={isActive}
                onClick={() => setSelectedVideoId(video.id)}
                className={`group w-full rounded-xl border p-3 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 ${
                  isActive
                    ? "border-teal-600 bg-teal-50"
                    : "border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50/80 hover:shadow-sm"
                }`}
              >
                <div className="flex items-start gap-3">
                  <div aria-hidden="true" className="grid h-12 w-14 shrink-0 place-items-center overflow-hidden rounded-lg bg-slate-100 sm:w-20">
                    {video.thumbnail_url ? (
                      <img src={video.thumbnail_url} alt="" className="h-full w-full object-cover" loading="lazy" />
                    ) : (
                      <Video className="h-5 w-5 text-slate-500" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className={`break-words text-sm font-bold leading-snug transition-colors duration-300 ${isActive ? "text-teal-950" : "text-slate-800 group-hover:text-black"}`}>{video.title}</p>
                    <p className={`mt-1 break-words text-xs font-medium ${isActive ? "text-teal-800" : "text-slate-600"}`}>{video.course}</p>
                  </div>
                </div>
              </button>
            );
          })}
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/60 pt-3">
          <button
            type="button"
            disabled={!canGoPrevious}
            onClick={() => setPage((current) => Math.max(1, current - 1))}
            className="min-h-11 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 disabled:cursor-not-allowed disabled:opacity-40 hover:bg-slate-50 transition-colors duration-200"
          >
            Trang trước
          </button>
          <span className="text-xs font-semibold tabular-nums text-slate-600">Trang {totalPages === 0 ? 0 : page}/{totalPages}</span>
          <button
            type="button"
            disabled={!canGoNext}
            onClick={() => setPage((current) => current + 1)}
            className="min-h-11 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 disabled:cursor-not-allowed disabled:opacity-40 hover:bg-slate-50 transition-colors duration-200"
          >
            Trang sau
          </button>
        </div>
      </aside>

      <div
        id="summaryhub-selection"
        tabIndex={-1}
        className="min-w-0 space-y-4 scroll-mt-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 summary-split:flex-1 summary-split:overflow-y-auto summary-split:p-1"
      >
        <div className="puq-pane puq-message-enter rounded-xl bg-white p-5 shadow-sm" style={{ animationDelay: "40ms" }}>
          <p className="text-sm font-semibold text-slate-900">Video đang chọn</p>
          {selectedVideo ? (
            <div className="mt-3 min-w-0 space-y-1.5 text-sm text-slate-700">
              <p className="mb-2 break-words text-[15px] font-bold leading-tight text-slate-900">{selectedVideo.title}</p>
              <div className="flex items-center gap-2 text-[13px] text-slate-500">
                <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-600">{selectedVideo.course}</span>
                <span>•</span>
                <span className="truncate">{selectedVideo.file_name}</span>
              </div>
            </div>
          ) : (
            <p className="mt-3 text-sm text-slate-500 italic">Chọn một bài giảng để bắt đầu tóm tắt AI.</p>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleSummarize}
              disabled={!selectedVideo || isSummarizing}
              className="group flex items-center justify-center gap-2 rounded-xl bg-teal-50 px-5 py-3 text-sm font-semibold text-teal-800 border border-teal-100 transition hover:bg-teal-100 active:scale-95 disabled:pointer-events-none disabled:opacity-50"
            >
              {isSummarizing ? "Đang xử lý..." : (
                <>
                   <svg className="h-4 w-4 text-teal-600" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                     <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" />
                   </svg>
                   Tóm tắt Audio/Video
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => {
                if (!canDiscussInChat || !selectedVideo) return;
                onDiscussInChat({
                  title: selectedVideo.title,
                  subtitle: `video_id=${selectedVideo.video_id}`,
                  summaryText,
                });
              }}
              disabled={!canDiscussInChat}
              className="group flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white transition hover:bg-slate-800 active:scale-95 disabled:pointer-events-none disabled:opacity-50"
            >
               Thảo luận trong Chatspace &rarr;
            </button>
          </div>

          {!canDiscussInChat && !summaryError ? (
            <p className="mt-2 text-[13px] text-slate-600">Tóm tắt để kích hoạt chế độ thảo luận sâu.</p>
          ) : null}

          {summaryError ? <p role="alert" className="mt-2 text-sm text-red-700">{summaryError}</p> : null}
        </div>

        {isSummarizing ? (
          <div role="status" aria-label="Đang tạo bản tóm tắt" className="puq-pane rounded-xl border border-slate-200/60 bg-white p-4 shadow-sm sm:p-8">
             <SummaryLoading />
          </div>
        ) : null}

        {summaryText ? (
          <div className="puq-pane rounded-xl bg-white/80 p-5 shadow-sm pr-2 border border-slate-200/60">
            <p className="mb-2 text-sm font-semibold text-teal-800">Kết quả tóm tắt AI</p>
            <MessageList
              messages={[{ id: "1", role: "assistant", content: summaryText }]}
            />
          </div>
        ) : null}
      </div>
    </div>
  );
}

export default function WorkspacePage() {
  const { section } = useParams<{ section: string }>();
  const navigate = useNavigate();
  const activeSection = (section as AppSection) || "chatspace";
  const isSummaryHub = activeSection === "summaryhub";

  const {
    conversationId,
    messages,
    sessions,
    isLoading,
    error,
    clearError,
    sendPrompt,
    retryLastFailedPrompt,
    canRetryLastFailedPrompt,
    clearConversation,
    addMessage,
    streamingStatus,
    switchSession,
    logout,
  } = useConversationStore();

  const [summaryContext, setSummaryContext] = useState<DiscussionContext | null>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);

  // Chuyển đổi format sessions sang format sidebar mong muốn
  const historyItems = useMemo(() => {
    return sessions.map(s => ({
      id: s.session_id,
      title: s.title,
      subtitle: new Date(s.created_at).toLocaleString("vi-VN", {
        day: "2-digit",
        month: "2-digit",
        year: "2-digit",
        hour: "2-digit",
        minute: "2-digit"
      })
    }));
  }, [sessions]);

  // Auto-scroll to bottom when message content changes.
  useEffect(() => {
    const container = scrollRef.current;
    if (!container) return;

    const frameId = window.requestAnimationFrame(() => {
      container.scrollTo({
        top: container.scrollHeight,
        behavior: "smooth"
      });
    });

    return () => window.cancelAnimationFrame(frameId);
  }, [messages]);

  const handleSectionChange = (newSection: AppSection) => {
    navigate(`/workspace/${newSection}`);
  };

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  return (
    <div className={`relative z-10 flex h-screen overflow-hidden bg-slate-100/40 ${isSummaryHub ? "supports-[height:100dvh]:h-dvh max-lg:[&>aside]:hidden" : ""}`}>
      <ConversationSidebar
        activeSection={activeSection}
        onChangeSection={handleSectionChange}
        conversationId={conversationId}
        historyItems={historyItems}
        onNewConversation={() => { clearConversation(); setSummaryContext(null); }}
        onSelectConversation={(id) => switchSession(id)}
      />
      <main className="flex min-w-0 flex-1 flex-col">
        <header className={`flex h-[72px] shrink-0 items-center justify-between border-b border-slate-200/50 bg-white/30 px-8 backdrop-blur-2xl ${isSummaryHub ? "max-sm:gap-2 max-sm:px-3" : ""}`}>
          <div className="flex items-center gap-4">
            <h2 className="font-['Plus_Jakarta_Sans',sans-serif] text-[1.1rem] font-bold text-slate-800">
              {activeSection === "chatspace" ? "Chatspace" : "Trung tâm tóm tắt"}
            </h2>
            <div className={`flex items-center gap-2 rounded-full border border-slate-200/60 bg-white/60 px-3 py-1 shadow-sm ${isSummaryHub ? "max-sm:hidden" : ""}`}>
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
              </span>
              <p className="puq-mono text-[11px] font-semibold text-slate-500">ID: {conversationId.split("-")[0]}</p>
            </div>
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => navigate("/gateway")}
              aria-label="Không gian"
              className={`flex items-center gap-2 rounded-xl border border-transparent bg-white/80 px-4 py-2 text-[13px] font-semibold text-slate-600 shadow-sm transition hover:border-slate-200 hover:bg-white active:scale-95 ${isSummaryHub ? "max-sm:h-11 max-sm:w-11 max-sm:justify-center max-sm:p-0" : ""}`}
            >
              <svg className="h-4 w-4 text-slate-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M4 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2zM14 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z" />
              </svg>
              <span className={isSummaryHub ? "max-sm:hidden" : undefined}>Không gian</span>
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="flex h-[36px] w-[36px] items-center justify-center rounded-xl bg-slate-200/50 text-slate-500 transition hover:bg-red-50 hover:text-red-500 active:scale-95"
              aria-label="Đăng xuất"
              title="Đăng xuất"
            >
              <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                 <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1" />
              </svg>
            </button>
          </div>
        </header>

        <div className="min-h-0 flex-1 relative overflow-hidden">
          <AnimatePresence mode="wait">
            {isSummaryHub ? (
              <motion.div
                key="summaryhub"
                initial={{ opacity: 0, scale: 0.98, y: 8 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.98, y: -8 }}
                transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
                className="h-full overflow-y-auto p-3 sm:p-6 summary-split:overflow-hidden"
              >
                <SummaryHubPanel
                  onDiscussInChat={(context) => {
                    setSummaryContext(context);
                    // Inject summary vào Chatspace như tin nhắn AI đầu tiên
                    // để Supervisor Agent thấy context trong chat_history
                    if (context.summaryText) {
                      addMessage({
                        role: "assistant",
                        content: `📋 **Tóm tắt video: ${context.title}**\n\n${context.summaryText}`,
                      });
                    }
                    handleSectionChange("chatspace");
                  }}
                />
              </motion.div>
            ) : (
              <motion.div
                key="chatspace"
                initial={{ opacity: 0, scale: 0.98, y: 8 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.98, y: -8 }}
                transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
                className="flex h-full flex-col"
              >
                {error ? (
                  <div className="mx-6 mt-6 mb-2 flex items-center justify-between rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                    <span>Gửi câu hỏi thất bại: {error}</span>
                    <div className="flex items-center gap-3">
                      {canRetryLastFailedPrompt ? (
                        <button type="button" onClick={retryLastFailedPrompt} className="text-red-700 underline">
                          Thử lại
                        </button>
                      ) : null}
                      <button type="button" onClick={clearError} className="text-red-700 underline">
                        Đóng
                      </button>
                    </div>
                  </div>
                ) : null}

                <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-6 py-8">
                  {summaryContext ? (
                    <div className="mx-auto max-w-4xl mb-4 rounded-xl border border-cyan-200 bg-cyan-50/50 p-4 text-sm text-cyan-900 shadow-sm backdrop-blur-sm">
                      <div className="flex items-center gap-2 mb-1">
                        <div className="h-2 w-2 rounded-full bg-cyan-400 animate-pulse" />
                        <p className="font-bold">Đang thảo luận từ Summary Hub</p>
                      </div>
                      <p className="font-medium text-cyan-800">{summaryContext.title}</p>
                      <p className="puq-mono text-xs text-cyan-700/70 mt-1">{summaryContext.subtitle}</p>
                    </div>
                  ) : null}
                  <div className="mx-auto max-w-4xl">
                    <MessageList messages={messages} isLoading={isLoading} streamingStatus={streamingStatus} />
                  </div>
                </div>
                <div className="w-full max-w-4xl mx-auto px-6 pb-8 pt-2">
                  <ChatInput
                    disabled={isLoading}
                    onSubmit={sendPrompt}
                    contextPill={summaryContext}
                    onClearContextPill={() => setSummaryContext(null)}
                  />
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </main>
    </div>
  );
}

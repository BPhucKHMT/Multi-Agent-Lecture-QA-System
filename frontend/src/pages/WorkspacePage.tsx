import { useState, useMemo, useEffect, useRef } from "react";
import { ArrowRight, ExternalLink, LayoutGrid, LogOut, Menu, Video } from "lucide-react";
import { Link, useParams, useNavigate } from "react-router-dom";
import ChatInput from "../components/chat/ChatInput";
import ChatScrollArea from "../components/chat/ChatScrollArea";
import MessageList from "../components/chat/MessageList";
import MarkdownRenderer from "../components/chat/MarkdownRenderer";
import ConversationSidebar from "../components/sidebar/ConversationSidebar";
import { useConversationStore } from "../store/conversationStore";
import { getVideos, summarizeVideo } from "../lib/api/videos";
import type { VideoItem, VideoListResponse } from "../types/api";
import type { AppSection, DiscussionContext } from "../types/app";
import "katex/dist/katex.min.css";

const DESKTOP_MEDIA_QUERY = "(min-width: 1024px)";

function getLectureSourceUrl(value: VideoItem["video_url"]): string | null {
  if (typeof value !== "string" || !/^https?:\/\/[^/\\\s]/i.test(value)) {
    return null;
  }

  try {
    return new URL(value).href;
  } catch {
    return null;
  }
}

type CatalogRequest = { query: string; page: number };
type CatalogResult = { request: CatalogRequest; response: VideoListResponse | null };

function SummaryHubPanel({
  onDiscussInChat,
}: {
  onDiscussInChat: (context: DiscussionContext) => void;
}) {
  const [searchText, setSearchText] = useState("");
  const [catalogRequest, setCatalogRequest] = useState<CatalogRequest>({ query: "", page: 1 });
  const [catalogResult, setCatalogResult] = useState<CatalogResult | null>(null);
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  const [isSummarizing, setIsSummarizing] = useState(false);
  const [summaryOutcome, setSummaryOutcome] = useState<{
    videoId: string;
    text?: string;
    error?: string;
  } | null>(null);

  useEffect(() => {
    let active = true;
    getVideos({ ...catalogRequest, pageSize: 12 })
      .then((response) => {
        if (active) setCatalogResult({ request: catalogRequest, response });
      })
      .catch(() => {
        if (active) setCatalogResult({ request: catalogRequest, response: null });
      });

    return () => {
      active = false;
    };
  }, [catalogRequest]);

  const { query, page } = catalogRequest;
  const trimmedSearch = searchText.trim();
  const isSearchPending = trimmedSearch !== query;
  const currentResult = !isSearchPending && catalogResult?.request === catalogRequest ? catalogResult : null;
  const isLoadingVideos = currentResult === null;
  const catalog = currentResult?.response;
  const videos = catalog?.videos ?? [];
  const selectedVideo = videos.find((video) => video.id === selectedVideoId) ?? videos[0] ?? null;
  const canGoPrevious = !isSearchPending && page > 1;
  const canGoNext = Boolean(catalog && page < catalog.total_pages);

  const applySearch = () => {
    if (isSearchPending || page !== 1) {
      setCatalogRequest({ query: trimmedSearch, page: 1 });
    }
  };

  useEffect(() => {
    if (!isSearchPending) return;
    const timeoutId = window.setTimeout(() => {
      setCatalogRequest({ query: trimmedSearch, page: 1 });
    }, 250);
    return () => window.clearTimeout(timeoutId);
  }, [isSearchPending, trimmedSearch]);

  useEffect(() => {
    setSummaryOutcome(null);
  }, [selectedVideo?.id]);

  const handleSummarize = async () => {
    if (!selectedVideo) return;
    if (!selectedVideo.video_id?.trim()) {
      setSummaryOutcome({ videoId: selectedVideo.id, error: "This video does not have an ID to summarize." });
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
        error: error instanceof Error ? error.message : "Unable to summarize the video.",
      });
    } finally {
      setIsSummarizing(false);
    }
  };

  const currentSummary = summaryOutcome?.videoId === selectedVideo?.id ? summaryOutcome : null;
  const summaryText = currentSummary?.text;
  const summaryError = currentSummary?.error;
  const canDiscussInChat = !isSummarizing && Boolean(summaryText);
  const lectureSourceUrl = getLectureSourceUrl(selectedVideo?.video_url);

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-5 summary-split:h-full summary-split:flex-row">
      <aside
        aria-labelledby="summaryhub-catalog"
        className="flex min-w-0 flex-col rounded-xl border border-slate-200 bg-white summary-split:order-last summary-split:w-[clamp(17rem,34%,23rem)] summary-split:shrink-0"
      >
        <div className="border-b border-slate-200 p-3 sm:p-4">
          <h2 id="summaryhub-catalog" className="text-base font-bold tracking-tight">Video list</h2>
          <form
            className="mt-3"
            onSubmit={(event) => {
              event.preventDefault();
              applySearch();
            }}
          >
            <label htmlFor="summaryhub-search" className="mb-1 block text-sm font-medium text-slate-700">
              Search videos
            </label>
            <div className="flex gap-2">
              <input
                id="summaryhub-search"
                name="query"
                type="search"
                autoComplete="off"
                value={searchText}
                onChange={(event) => setSearchText(event.target.value)}
                className="puq-field min-w-0 flex-1"
              />
              <button type="submit" className="puq-button shrink-0">Search</button>
            </div>
          </form>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-x-2 text-xs">
            <p role="status" className="text-slate-600">
              {isLoadingVideos ? "Loading videos…" : catalog && `${catalog.total} video${catalog.total === 1 ? "" : "s"}`}
            </p>
            {selectedVideo && (
              <a href="#summaryhub-selection" className="inline-flex min-h-11 items-center rounded font-semibold text-teal-800 underline underline-offset-4 hover:text-teal-950 summary-split:hidden">
                Jump to selected video
              </a>
            )}
          </div>
        </div>

        <div className="summary-split:min-h-0 summary-split:flex-1 summary-split:overflow-y-auto">
          {isLoadingVideos && (
            <div aria-hidden="true" className="divide-y divide-slate-200">
              {Array.from({ length: 6 }, (_, index) => (
                <div key={index} className="flex items-center gap-3 px-3 py-3 sm:px-4">
                  <div className="puq-skeleton h-10 w-16 shrink-0" />
                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="puq-skeleton h-3 w-full" />
                    <div className="puq-skeleton h-3 w-2/3" />
                  </div>
                </div>
              ))}
            </div>
          )}

          {catalog === null && (
            <div className="m-3 rounded-md border border-red-200 bg-red-50 p-3">
              <p role="alert" className="text-sm text-red-800">Unable to load videos.</p>
              <button type="button" onClick={() => setCatalogRequest({ query, page })} className="puq-button mt-3">
                Retry
              </button>
            </div>
          )}

          {catalog && videos.length === 0 && (
            <p role="status" className="px-4 py-5 text-sm leading-6 text-slate-600">
              No matching videos found.
            </p>
          )}

          {videos.length > 0 && (
            <ul className="divide-y divide-slate-200">
              {videos.map((video) => (
                <li key={video.id}>
                  <button
                    type="button"
                    aria-pressed={selectedVideo?.id === video.id}
                    onClick={() => setSelectedVideoId(video.id)}
                    className="flex w-full items-start gap-3 px-3 py-3 text-left transition-colors hover:bg-slate-50 focus-visible:-outline-offset-2 aria-pressed:bg-teal-50 sm:px-4"
                  >
                    <span className="grid h-10 w-16 shrink-0 place-items-center overflow-hidden rounded bg-slate-100">
                      {video.thumbnail_url ? (
                        <img src={video.thumbnail_url} alt="" className="h-full w-full object-cover" loading="lazy" />
                      ) : (
                        <Video aria-hidden="true" className="h-4 w-4 text-slate-500" />
                      )}
                    </span>
                    <span className="min-w-0">
                      <span className="block break-words text-sm font-semibold leading-snug">{video.title}</span>
                      <span className="mt-1 block break-words text-xs leading-4 text-slate-600">{video.course}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 p-3">
          <button
            type="button"
            disabled={!canGoPrevious}
            onClick={() => setCatalogRequest({ query, page: page - 1 })}
            className="puq-button px-2 text-xs"
          >
            Previous page
          </button>
          <span className="text-xs font-medium tabular-nums text-slate-600">
            {catalog ? `Page ${catalog.total_pages === 0 ? 0 : page}/${catalog.total_pages}` : !isSearchPending && `Page ${page}`}
          </span>
          <button
            type="button"
            disabled={!canGoNext}
            onClick={() => setCatalogRequest({ query, page: page + 1 })}
            className="puq-button px-2 text-xs"
          >
            Next page
          </button>
        </div>
      </aside>

      <div className="min-w-0 summary-split:flex-1 summary-split:overflow-y-auto">
        <section
          id="summaryhub-selection"
          tabIndex={-1}
          aria-labelledby="summaryhub-selection-heading"
          className="scroll-mt-3 rounded-xl border border-slate-200 bg-white p-4 sm:p-6"
        >
          <h2 id="summaryhub-selection-heading" className="text-sm font-semibold text-slate-600">Selected video</h2>

          {selectedVideo ? (
            <>
              <h3 className="mt-2 break-words text-xl font-bold leading-snug tracking-tight sm:text-2xl">
                {selectedVideo.title}
              </h3>
              <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-sm text-slate-600">
                <span className="max-w-full break-words">{selectedVideo.course}</span>
                <span className="max-w-full break-all">{selectedVideo.file_name}</span>
              </p>

              <div className="mt-5 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleSummarize}
                  disabled={isSummarizing}
                  className={`puq-button ${canDiscussInChat ? "" : "puq-button-primary"}`}
                >
                  {isSummarizing ? "Summarizing…" : "Summarize lecture"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (!canDiscussInChat) return;
                    onDiscussInChat({
                      title: selectedVideo.title,
                      summaryText,
                    });
                  }}
                  disabled={!canDiscussInChat}
                  className={`puq-button ${canDiscussInChat ? "puq-button-primary" : ""}`}
                >
                  Discuss in Chatspace
                  <ArrowRight aria-hidden="true" className="h-4 w-4" />
                </button>
                {lectureSourceUrl && (
                  <a href={lectureSourceUrl} target="_blank" rel="noopener noreferrer" className="puq-button">
                    Watch original lecture
                    <ExternalLink aria-hidden="true" className="h-4 w-4" />
                    <span className="sr-only"> (opens in a new tab)</span>
                  </a>
                )}
              </div>
            </>
          ) : (
            <p className="mt-2 text-sm leading-6 text-slate-600">Select a video from the list to generate a summary.</p>
          )}

          {summaryError && (
            <p role="alert" className="mt-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
              {summaryError}
            </p>
          )}

          <div role="status" className="sr-only">
            {selectedVideo && isSummarizing ? "Generating summary…" : summaryText && "Summary is ready."}
          </div>

          {selectedVideo && isSummarizing && (
            <div aria-hidden="true" className="mt-5 space-y-3 border-t border-slate-200 pt-5 text-sm text-slate-700">
              <p>Generating summary…</p>
              <div aria-hidden="true" className="max-w-lg space-y-2">
                <div className="puq-skeleton h-3 w-full" />
                <div className="puq-skeleton h-3 w-4/5" />
                <div className="puq-skeleton h-3 w-2/3" />
              </div>
            </div>
          )}

          {summaryText && (
            <article aria-labelledby="summaryhub-result" className="mt-5 border-t border-slate-200 pt-5">
              <h3 id="summaryhub-result" className="mb-3 text-base font-bold">AI Summary</h3>
              <MarkdownRenderer className="max-w-prose" content={summaryText} />
            </article>
          )}
        </section>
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
    chatTurn,
    historyLoadFailed,
    error,
    clearError,
    sendPrompt,
    retryLastFailedPrompt,
    retryConversationLoad,
    canRetryLastFailedPrompt,
    clearConversation,
    addMessage,
    streamingStatus,
    switchSession,
    deletingSessionId,
    deleteConversation,
    submitFeedback,
    removeFeedback,
    logout,
  } = useConversationStore();

  const [summaryContext, setSummaryContext] = useState<DiscussionContext | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [isDesktop, setIsDesktop] = useState(() => window.matchMedia(DESKTOP_MEDIA_QUERY).matches);
  const sidebarDialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const media = window.matchMedia(DESKTOP_MEDIA_QUERY);
    const updateLayout = () => {
      if (media.matches) sidebarDialogRef.current?.close();
      setIsDesktop(media.matches);
    };
    updateLayout();
    media.addEventListener("change", updateLayout);
    return () => media.removeEventListener("change", updateLayout);
  }, []);
  const chatInputRef = useRef<HTMLInputElement>(null);
  const isChatBusy = isLoading || chatTurn === "pending";
  const errorMessage = error && (canRetryLastFailedPrompt ? `Failed to send question. ${error}` : error);
  let chatAnnouncement = "";
  if (errorMessage) {
    chatAnnouncement = canRetryLastFailedPrompt ? `${errorMessage} Select Retry to send your question again.` : errorMessage;
    if (historyLoadFailed) chatAnnouncement = `${errorMessage} Select Retry to reload the conversation.`;
  } else if (isChatBusy) {
    chatAnnouncement = streamingStatus?.trim() || "Generating response...";
  } else if (chatTurn === "complete") {
    chatAnnouncement = "Response is ready.";
  }

  // Transform sessions into the format expected by the sidebar
  const historyItems = useMemo(() => {
    return sessions.map(s => ({
      id: s.session_id,
      title: s.title,
      subtitle: new Date(s.created_at).toLocaleString("en-US", {
        day: "2-digit",
        month: "2-digit",
        year: "2-digit",
        hour: "2-digit",
        minute: "2-digit"
      })
    }));
  }, [sessions]);

  const closeSidebar = () => sidebarDialogRef.current?.close();

  const handleSectionChange = (newSection: AppSection) => {
    closeSidebar();
    navigate(`/workspace/${newSection}`);
  };

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  const sidebar = (
    <ConversationSidebar
      activeSection={activeSection}
      onChangeSection={handleSectionChange}
      conversationId={conversationId}
      historyItems={historyItems}
      onNewConversation={() => {
        closeSidebar();
        clearConversation();
        setSummaryContext(null);
      }}
      onSelectConversation={(id) => {
        closeSidebar();
        void switchSession(id);
      }}
      deletingSessionId={deletingSessionId}
      isCurrentConversationBusy={isChatBusy}
      deleteError={deleteError}
      onDeleteConversation={async (id) => {
        setDeleteError(null);
        try {
          if (await deleteConversation(id)) {
            setSummaryContext(null);
            closeSidebar();
          }
          return true;
        } catch {
          setDeleteError("Unable to delete conversation. Please try again.");
          return false;
        }
      }}
      onClose={isDesktop ? undefined : closeSidebar}
    />
  );

  return (
    <div className="fixed inset-x-0 top-0 flex h-screen overflow-clip bg-white supports-[height:100dvh]:h-dvh">
      {isDesktop ? (
        <div className="w-[17rem] shrink-0">{sidebar}</div>
      ) : (
        <dialog
          ref={sidebarDialogRef}
          id="workspace-navigation"
          aria-label="PUQ workspace navigation"
          onClick={(event) => {
            if (event.target === event.currentTarget) closeSidebar();
          }}
          className="fixed inset-y-0 left-0 right-auto m-0 h-full max-h-none w-[calc(100%-2rem)] max-w-[320px] bg-white p-0 backdrop:bg-slate-900/40 supports-[height:100dvh]:h-dvh"
        >
          {sidebar}
        </dialog>
      )}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-slate-200 px-3 sm:px-8">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            {!isDesktop && (
              <button
                type="button"
                aria-label="Open navigation"
                aria-haspopup="dialog"
                aria-controls="workspace-navigation"
                onClick={(event) => {
                  event.currentTarget.focus();
                  sidebarDialogRef.current?.showModal();
                }}
                className="grid h-11 w-11 shrink-0 place-items-center rounded-md text-slate-700 hover:bg-slate-100"
              >
                <Menu aria-hidden="true" className="h-5 w-5" />
              </button>
            )}
            <h1 className="text-base font-bold leading-tight tracking-tight sm:text-lg">
              {isSummaryHub ? "Summary Hub" : "Chatspace"}
            </h1>
          </div>
          <div className="flex shrink-0 items-center gap-1 sm:gap-2">
            <Link to="/gateway" aria-label="Workspace" className="puq-button w-11 px-0 sm:w-auto sm:px-3">
              <LayoutGrid aria-hidden="true" className="h-4 w-4" />
              <span className="hidden sm:inline">Workspace</span>
            </Link>
            <button
              type="button"
              onClick={handleLogout}
              className="grid h-11 w-11 place-items-center rounded-md text-slate-600 hover:bg-slate-100"
              aria-label="Log out"
              title="Log out"
            >
              <LogOut aria-hidden="true" className="h-5 w-5" />
            </button>
          </div>
        </header>

        {isSummaryHub ? (
          <div key="summaryhub" className="min-h-0 flex-1 overflow-y-auto bg-slate-50 p-3 sm:p-6 summary-split:overflow-hidden">
            <SummaryHubPanel
              onDiscussInChat={(context) => {
                setSummaryContext(context);
                // Append the summary to history so follow-up questions have context.
                if (context.summaryText) {
                  addMessage({
                    role: "assistant",
                    content: `**Video summary: ${context.title}**\n\n${context.summaryText}`,
                  });
                }
                handleSectionChange("chatspace");
              }}
            />
          </div>
        ) : (
          <div key="chatspace" className="flex min-h-0 flex-1 flex-col">
            <div role="status" aria-atomic="true" className="sr-only">{chatAnnouncement}</div>
            {errorMessage && (
              <div className="px-4 pt-4 sm:px-8">
                <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-x-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
                  <p className="min-w-0 break-words">{errorMessage}</p>
                  <div className="flex shrink-0 items-center gap-3">
                    {(historyLoadFailed || canRetryLastFailedPrompt) && (
                      <button
                        type="button"
                        onClick={(event) => {
                          if (document.activeElement === event.currentTarget) {
                            chatInputRef.current?.focus({ preventScroll: true });
                          }
                          if (historyLoadFailed) void retryConversationLoad();
                          else void retryLastFailedPrompt();
                        }}
                        className="min-h-11 font-semibold underline underline-offset-4"
                      >
                        Retry
                      </button>
                    )}
                    {!historyLoadFailed && (
                      <button type="button" onClick={clearError} className="min-h-11 font-semibold underline underline-offset-4">
                        Dismiss
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            <ChatScrollArea key={messages[0]?.id} className="px-4 py-5 sm:px-8 sm:py-8" busy={isChatBusy}>
              <div className="mx-auto max-w-3xl">
                {(!historyLoadFailed || messages.length > 0) && (
                  <MessageList
                    messages={messages}
                    isLoading={isLoading}
                    streamingStatus={streamingStatus}
                    onFeedbackSave={submitFeedback}
                    onFeedbackRemove={removeFeedback}
                  />
                )}
              </div>
            </ChatScrollArea>
            <div className="border-t border-slate-200 bg-white px-4 py-3 sm:px-8 sm:py-4">
              <div className="mx-auto max-w-3xl">
                <ChatInput
                  inputRef={chatInputRef}
                  disabled={isChatBusy || historyLoadFailed || deletingSessionId === conversationId}
                  onSubmit={sendPrompt}
                  contextPill={summaryContext}
                  onClearContextPill={() => setSummaryContext(null)}
                />
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

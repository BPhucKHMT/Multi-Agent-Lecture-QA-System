import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowDown } from "lucide-react";

const FOLLOW_DISTANCE = 64;

function isNearBottom(scroller: HTMLDivElement) {
  return scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop <= FOLLOW_DISTANCE;
}

function scrollToBottom(scroller: HTMLDivElement) {
  scroller.scrollTo({ top: scroller.scrollHeight, behavior: "instant" });
  return scroller.scrollTop;
}

export default function ChatScrollArea({ children, className, busy }: {
  children: ReactNode;
  className: string;
  busy: boolean;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const followingRef = useRef(true);
  const lastScrollTop = useRef(0);
  const [showReturn, setShowReturn] = useState(false);

  useLayoutEffect(() => {
    const scroller = scrollRef.current;
    const content = contentRef.current;
    if (!scroller || !content) return;

    function followContent(scroller: HTMLDivElement) {
      if (!followingRef.current && !isNearBottom(scroller)) return;
      followingRef.current = true;
      setShowReturn(false);
      lastScrollTop.current = scrollToBottom(scroller);
    }

    followContent(scroller);
    const observer = new ResizeObserver(() => followContent(scroller));
    observer.observe(scroller);
    observer.observe(content);
    return () => observer.disconnect();
  }, []);

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div
        ref={scrollRef}
        role="region"
        aria-label="Messages"
        aria-busy={busy}
        tabIndex={0}
        onScroll={(event) => {
          const scroller = event.currentTarget;
          // Ignore delayed scroll events after a previous programmatic scroll.
          if (scroller.scrollTop === lastScrollTop.current) return;
          lastScrollTop.current = scroller.scrollTop;
          followingRef.current = isNearBottom(scroller);
          setShowReturn(!followingRef.current);
        }}
        className={`min-h-0 flex-1 overflow-y-auto focus-visible:outline focus-visible:-outline-offset-2 focus-visible:outline-teal-600 ${className}`}
      >
        <div ref={contentRef}>{children}</div>
      </div>
      {showReturn && (
        <button
          type="button"
          className="absolute bottom-2 inline-flex min-h-11 max-w-[calc(100%-1rem)] items-center gap-2 self-center rounded-full border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 shadow-md hover:text-teal-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600"
          onClick={() => {
            const scroller = scrollRef.current;
            if (!scroller) return;
            followingRef.current = true;
            setShowReturn(false);
            scroller.focus({ preventScroll: true });
            lastScrollTop.current = scrollToBottom(scroller);
          }}
        >
          <ArrowDown aria-hidden="true" className="h-4 w-4 shrink-0" />
          Jump to latest message
        </button>
      )}
    </div>
  );
}

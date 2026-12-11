import { Play } from "lucide-react";
import { memo } from "react";
import { buildCitationItems } from "../../lib/utils/citation";
import type { RagResponse } from "../../types/rag";

type CitationListProps = {
  response: RagResponse;
};

export default memo(function CitationList({ response }: CitationListProps) {
  const citations = buildCitationItems(response.text, response);

  if (citations.length === 0) {
    return null;
  }

  return (
    <div className="border-t border-slate-200 pt-4">
      <p className="mb-2 text-xs font-semibold text-slate-600">Nguồn tham khảo từ bài giảng</p>
      <ul className="space-y-1">
        {citations.map((citation, index) => (
          <li key={`${citation.marker}-${index}`}>
            <a
              href={citation.video_url || "#"}
              target="_blank"
              rel="noreferrer"
              className="flex min-h-11 items-center gap-3 rounded-md px-2 py-1 text-sm text-teal-800 hover:bg-teal-50"
            >
              <Play aria-hidden="true" className="h-4 w-4 shrink-0" />
              <span className="min-w-0 break-words font-medium">
                {citation.marker} {citation.title || "Video bài giảng"}
              </span>
              <span className="ml-auto shrink-0 text-xs tabular-nums text-slate-600">
                {citation.start_timestamp}
              </span>
              <span className="sr-only"> (mở trong thẻ mới)</span>
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
});

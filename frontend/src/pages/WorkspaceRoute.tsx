import { lazy, Suspense } from "react";
import { Link } from "react-router-dom";

function WorkspaceLoadError() {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="space-y-3 rounded-md border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        <p role="alert">Không thể tải không gian làm việc.</p>
        <div className="flex flex-wrap items-center gap-4">
          <button type="button" onClick={() => window.location.reload()} className="underline">
            Tải lại trang
          </button>
          <Link to="/gateway" className="underline">Về cổng không gian</Link>
        </div>
      </div>
    </main>
  );
}

const WorkspacePage = lazy(() =>
  import("./WorkspacePage").catch((error: unknown) => {
    console.error("Không thể tải không gian làm việc.", error);
    return { default: WorkspaceLoadError };
  }),
);

export default function WorkspaceRoute() {
  return (
    <Suspense
      fallback={
        <main className="grid min-h-dvh place-items-center p-6 text-sm font-medium text-slate-600">
          <p role="status">Đang tải không gian làm việc…</p>
        </main>
      }
    >
      <WorkspacePage />
    </Suspense>
  );
}

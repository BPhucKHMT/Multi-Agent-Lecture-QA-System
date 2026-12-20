import { lazy, Suspense } from "react";
import { Link } from "react-router-dom";

function WorkspaceLoadError() {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="space-y-3 rounded-md border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        <p role="alert">Unable to load the workspace.</p>
        <div className="flex flex-wrap items-center gap-4">
          <button type="button" onClick={() => window.location.reload()} className="underline">
            Reload page
          </button>
          <Link to="/gateway" className="underline">Back to workspace</Link>
        </div>
      </div>
    </main>
  );
}

const WorkspacePage = lazy(() =>
  import("./WorkspacePage").catch((error: unknown) => {
    console.error("Unable to load the workspace.", error);
    return { default: WorkspaceLoadError };
  }),
);

export default function WorkspaceRoute() {
  return (
    <Suspense
      fallback={
        <main className="grid min-h-dvh place-items-center p-6 text-sm font-medium text-slate-600">
          <p role="status">Loading workspace…</p>
        </main>
      }
    >
      <WorkspacePage />
    </Suspense>
  );
}

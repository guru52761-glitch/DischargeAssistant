import { Link } from "react-router-dom";
import type { DocumentSummary } from "../../api/types";
import { StatusBadge, isProcessing } from "../../components/StatusBadge";

export function DocStatusCard({ doc }: { doc: DocumentSummary }) {
  const ready = ["published", "verified", "needs_review"].includes(doc.status);
  return (
    <article className="card flex flex-col gap-3 p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-[15px] font-bold text-ink-900">{doc.filename}</p>
          <p className="mt-0.5 text-xs text-ink-500">
            {doc.hospital || "Self upload"}
            {doc.created_at ? ` · ${new Date(doc.created_at).toLocaleDateString()}` : ""}
            {doc.page_count ? ` · ${doc.page_count} page${doc.page_count === 1 ? "" : "s"}` : ""}
          </p>
        </div>
        <StatusBadge status={doc.status} />
      </div>

      {isProcessing(doc.status) && (
        <div className="space-y-1.5" aria-label="Processing stages">
          {[
            ["Reading the document", ["extracting_text"]],
            ["Finding what matters", ["extracting", "organizing", "simplifying"]],
            ["Checking against the source", ["verifying"]],
          ].map(([label, stages]) => {
            const done = !(stages as string[]).includes(doc.status);
            return (
              <div key={label as string} className="flex items-center gap-2 text-xs">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${done ? "bg-brand-400" : "bg-sky-500 animate-pulse-dot"}`}
                />
                <span className={done ? "text-ink-500" : "font-semibold text-ink-900"}>{label}</span>
              </div>
            );
          })}
        </div>
      )}

      {doc.status === "needs_review" && doc.open_flags > 0 && (
        <p className="rounded-xl bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">
          {doc.open_flags} detail{doc.open_flags === 1 ? " is" : "s are"} unclear and waiting for your care
          team. The rest of your plan is ready.
        </p>
      )}
      {doc.status === "failed" && (
        <p className="rounded-xl bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
          {doc.status_reason || "We could not process this file."}
        </p>
      )}

      <div className="mt-auto flex flex-wrap gap-2">
        {ready && (
          <Link to={`/app/documents/${doc.id}`} className="btn-primary !px-3.5 !py-2 text-xs">
            Open recovery plan
          </Link>
        )}
        {isProcessing(doc.status) && (
          <Link to={`/app/documents/${doc.id}`} className="btn-outline !px-3.5 !py-2 text-xs">
            View progress
          </Link>
        )}
      </div>
    </article>
  );
}

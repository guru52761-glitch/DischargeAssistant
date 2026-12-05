import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { reviewApi } from "../../api/endpoints";
import { ApiError } from "../../api/client";
import type { PageImage, ReviewFlag, ReviewQueue } from "../../api/types";
import { FullPageSpinner, Spinner } from "../../components/Loading";
import { StatusBadge } from "../../components/StatusBadge";

const FLAG_COPY: Record<string, string> = {
  missing: "A value is missing",
  ambiguous: "Ambiguous in the document",
  conflict: "Conflicts with another entry",
  low_ocr_confidence: "Low OCR confidence",
  simplification_drift: "Plain text drifts from source",
  unsupported_claim: "Value not found in source",
};

export function ReviewDocumentPage() {
  const { documentId = "" } = useParams();
  const [data, setData] = useState<ReviewQueue | null>(null);
  const [page, setPage] = useState<PageImage | null>(null);
  const [selected, setSelected] = useState<ReviewFlag | null>(null);
  const [correctedText, setCorrectedText] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);

  const load = useCallback(async () => {
    const res = await reviewApi.forDocument(documentId);
    setData(res);
    const firstOpen = res.flags.find((f) => f.status === "open") || res.flags[0] || null;
    setSelected(firstOpen);
    setCorrectedText(firstOpen?.item_text || "");
  }, [documentId]);

  useEffect(() => {
    load().catch((err) => setError(err instanceof ApiError ? err.message : "Could not load the review."));
  }, [load]);

  useEffect(() => {
    if (!selected?.source?.page_number) {
      setPage(null);
      return;
    }
    reviewApi
      .page(documentId, selected.source.page_number)
      .then(setPage)
      .catch(() => setPage(null));
  }, [documentId, selected]);

  if (error) {
    return (
      <div className="card mx-auto max-w-lg p-6 text-center">
        <p className="text-base font-bold text-ink-900">Review not available</p>
        <p className="mt-1 text-sm text-ink-500">{error}</p>
        <Link to="/review" className="btn-primary mt-4">
          Back to queue
        </Link>
      </div>
    );
  }
  if (!data) return <FullPageSpinner label="Loading the document…" />;

  const openFlags = data.flags.filter((f) => f.status === "open");

  const resolve = async (action: "confirm" | "correct" | "not_applicable") => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const res = await reviewApi.resolve(selected.id, {
        action,
        corrected_text: action === "correct" ? correctedText : undefined,
        comment: comment || undefined,
      });
      setFlash(
        res.remaining_flags === 0
          ? "All flags resolved. You can approve the document now."
          : `${res.remaining_flags} flag(s) still open.`,
      );
      setComment("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the decision.");
    } finally {
      setBusy(false);
    }
  };

  const approve = async () => {
    setBusy(true);
    setError(null);
    try {
      await reviewApi.approve(documentId);
      await load();
      setFlash("Document approved and published to the patient.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not approve the document.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <Link to="/review" className="text-xs font-semibold text-brand-700 hover:underline">
            ← Review queue
          </Link>
          <h1 className="mt-2 text-2xl font-extrabold text-ink-900">{data.document.filename}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-500">
            <StatusBadge status={data.document.status} small />
            <span>{data.document.hospital || "No hospital"}</span>
            <span>· {openFlags.length} open flag{openFlags.length === 1 ? "" : "s"}</span>
          </div>
        </div>
        <button className="btn-primary shrink-0" onClick={approve} disabled={busy || openFlags.length > 0 || data.document.status === "published"}>
          {data.document.status === "published" ? "Published" : "Approve & publish"}
        </button>
      </header>

      {flash && (
        <p role="status" className="rounded-xl bg-brand-50 px-4 py-3 text-sm font-medium text-brand-800">
          {flash}
        </p>
      )}
      {error && (
        <p role="alert" className="rounded-xl bg-red-50 px-4 py-3 text-sm font-medium text-red-700">
          {error}
        </p>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
        <section aria-labelledby="flags-title" className="card p-4">
          <h2 id="flags-title" className="section-title">
            Flags
          </h2>
          <ul className="mt-3 space-y-2">
            {data.flags.map((flag) => (
              <li key={flag.id}>
                <button
                  onClick={() => {
                    setSelected(flag);
                    setCorrectedText(flag.item_text || "");
                  }}
                  className={`w-full rounded-xl border px-3 py-2.5 text-left transition ${
                    selected?.id === flag.id
                      ? "border-brand-500 bg-brand-50"
                      : "border-black/5 bg-white hover:border-brand-200"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-bold uppercase tracking-wide text-amber-700">
                      {FLAG_COPY[flag.flag_type] || flag.flag_type}
                    </span>
                    <span className={`chip text-[10px] ${flag.status === "open" ? "bg-amber-100 text-amber-800" : "bg-emerald-50 text-emerald-700"}`}>
                      {flag.status}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-sm font-medium text-ink-900">{flag.item_text || "Document-level flag"}</p>
                  <p className="mt-0.5 line-clamp-2 text-[11px] text-ink-500">{flag.detail}</p>
                </button>
              </li>
            ))}
            {data.flags.length === 0 && <li className="text-sm text-ink-500">No flags on this document.</li>}
          </ul>
        </section>

        <div className="space-y-5">
          <section className="card p-5" aria-labelledby="source-title">
            <div className="flex items-center justify-between">
              <h2 id="source-title" className="section-title">
                Source page
              </h2>
              {page && (
                <span className="text-xs text-ink-500">
                  Page {page.page_number} · {page.extraction_method}
                  {page.mean_confidence !== null ? ` · ${Math.round(page.mean_confidence * 100)}% confidence` : ""}
                </span>
              )}
            </div>
            {selected?.source ? (
              <>
                <blockquote className="mt-3 rounded-xl border-l-4 border-brand-500 bg-brand-50 p-4 text-[15px] leading-relaxed text-ink-900">
                  “{selected.source.quoted_text}”
                </blockquote>
                {page?.image_data_url ? (
                  <img
                    src={page.image_data_url}
                    alt={`Scanned page ${page.page_number}`}
                    className="mt-3 max-h-72 w-full rounded-xl object-contain ring-1 ring-black/10"
                  />
                ) : page ? (
                  <pre className="scroll-thin mt-3 max-h-64 overflow-auto whitespace-pre-wrap rounded-xl bg-sand-50 p-3 font-mono text-[12px] leading-relaxed text-ink-700">
                    <Highlight text={page.text} start={selected.source.char_start} end={selected.source.char_end} />
                  </pre>
                ) : (
                  <p className="mt-3 text-sm text-ink-500">Page preview not available.</p>
                )}
              </>
            ) : (
              <p className="mt-3 text-sm text-ink-500">Select a flag to see its source.</p>
            )}
          </section>

          {selected && (
            <section className="card p-5" aria-labelledby="decision-title">
              <h2 id="decision-title" className="section-title">
                Decision
              </h2>
              <p className="mt-1 text-xs text-ink-500">
                Agent output is preserved. A correction is stored beside it and shown to the patient.
              </p>
              <label className="label mt-4" htmlFor="corrected">
                Corrected plain-language text (used with “Correct”)
              </label>
              <textarea
                id="corrected"
                className="input min-h-24"
                value={correctedText}
                onChange={(e) => setCorrectedText(e.target.value)}
                disabled={selected.status !== "open" || busy}
              />
              <label className="label mt-3" htmlFor="comment">
                Comment (optional, stored in the audit trail)
              </label>
              <input
                id="comment"
                className="input"
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="e.g. Confirmed against the prescription sheet"
                disabled={selected.status !== "open" || busy}
              />
              <div className="mt-4 flex flex-wrap gap-2">
                <button className="btn-primary" onClick={() => resolve("confirm")} disabled={busy || selected.status !== "open"}>
                  {busy ? <Spinner /> : null} Confirm as written
                </button>
                <button className="btn-outline" onClick={() => resolve("correct")} disabled={busy || selected.status !== "open" || !correctedText.trim()}>
                  Save correction
                </button>
                <button className="btn-ghost" onClick={() => resolve("not_applicable")} disabled={busy || selected.status !== "open"}>
                  Not applicable
                </button>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

function Highlight({ text, start, end }: { text: string; start: number; end: number }) {
  if (start >= text.length) return <>{text}</>;
  return (
    <>
      {text.slice(0, start)}
      <mark className="rounded bg-brand-200 text-brand-900">{text.slice(start, Math.min(end, text.length))}</mark>
      {text.slice(Math.min(end, text.length))}
    </>
  );
}

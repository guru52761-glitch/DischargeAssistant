import { useEffect, useState } from "react";
import { docsApi } from "../../api/endpoints";
import type { PlanItem } from "../../api/types";
import { Spinner } from "../../components/Loading";

/** Shows the exact source text (page + offsets) behind an item. */
export function SourceDrawer({
  documentId,
  item,
  onClose,
}: {
  documentId: string;
  item: PlanItem | null;
  onClose: () => void;
}) {
  const [pageText, setPageText] = useState<string | null>(null);
  const [pageImage, setPageImage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setPageText(null);
    setPageImage(null);
    if (!item?.source?.page_number) return;
    setLoading(true);
    docsApi
      .page(documentId, item.source.page_number)
      .then((page) => {
        setPageText(page.text);
        setPageImage(page.image_data_url);
      })
      .catch(() => setPageText(null))
      .finally(() => setLoading(false));
  }, [documentId, item]);

  if (!item) return null;
  const span = item.source;

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label="Source of this item">
      <button className="absolute inset-0 bg-black/30 backdrop-blur-[1px]" onClick={onClose} aria-label="Close" />
      <aside className="relative z-10 flex h-full w-full max-w-xl flex-col bg-white shadow-2xl">
        <header className="flex items-start justify-between border-b border-black/5 p-5">
          <div>
            <p className="eyebrow">From your document</p>
            <h2 className="mt-1 text-lg font-bold text-ink-900">
              {span ? `Page ${span.page_number} · characters ${span.char_start}–${span.char_end}` : "Source"}
            </h2>
          </div>
          <button className="btn-ghost !px-2 !py-1" onClick={onClose} aria-label="Close source panel">
            ✕
          </button>
        </header>
        <div className="scroll-thin flex-1 overflow-y-auto p-5">
          {span ? (
            <>
              <div className="rounded-xl border-l-4 border-brand-500 bg-brand-50 p-4">
                <p className="text-xs font-bold uppercase tracking-wide text-brand-700">Exact words</p>
                <p className="mt-1 text-[15px] leading-relaxed text-ink-900">“{span.quoted_text}”</p>
              </div>

              <div className="mt-5">
                <p className="text-xs font-bold uppercase tracking-wide text-ink-500">Plain language</p>
                <p className="mt-1 text-[15px] leading-relaxed text-ink-900">{item.text}</p>
              </div>

              <div className="mt-5">
                <p className="text-xs font-bold uppercase tracking-wide text-ink-500">Page text</p>
                {loading ? (
                  <Spinner />
                ) : pageText ? (
                  <p className="scroll-thin mt-1 max-h-64 overflow-y-auto whitespace-pre-wrap rounded-xl bg-sand-50 p-3 font-mono text-[12.5px] leading-relaxed text-ink-700">
                    <HighlightedText text={pageText} start={span.char_start} end={span.char_end} />
                  </p>
                ) : (
                  <p className="mt-1 text-sm text-ink-500">Page text is not available for this item.</p>
                )}
              </div>

              {pageImage && (
                <div className="mt-5">
                  <p className="text-xs font-bold uppercase tracking-wide text-ink-500">Page image</p>
                  <img
                    src={pageImage}
                    alt={`Page ${span.page_number} of the discharge document`}
                    className="mt-2 w-full rounded-xl ring-1 ring-black/10"
                  />
                </div>
              )}
            </>
          ) : (
            <p className="rounded-xl bg-amber-50 p-4 text-sm text-amber-800">
              This item has no source span. That should not happen for verified content — please
              report it to the care team.
            </p>
          )}
        </div>
      </aside>
    </div>
  );
}

function HighlightedText({ text, start, end }: { text: string; start: number; end: number }) {
  if (start >= text.length) return <>{text}</>;
  const before = text.slice(0, start);
  const hit = text.slice(start, Math.min(end, text.length));
  const after = text.slice(Math.min(end, text.length));
  return (
    <>
      {before}
      <mark className="rounded bg-brand-200 px-0.5 text-brand-900">{hit}</mark>
      {after}
    </>
  );
}

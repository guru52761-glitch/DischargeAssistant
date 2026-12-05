import { useEffect, useState } from "react";
import { docsApi } from "../../api/endpoints";
import type { Impact } from "../../api/types";

/** "Why this matters" panel: jargon simplified and traceability, from the patient's own doc. */
export function ImpactPanel({ documentId }: { documentId: string }) {
  const [impact, setImpact] = useState<Impact | null>(null);

  useEffect(() => {
    docsApi
      .impact(documentId)
      .then(setImpact)
      .catch(() => setImpact(null));
  }, [documentId]);

  return (
    <div className="card p-5">
      <p className="eyebrow">Why this matters</p>
      <h2 className="mt-1 text-sm font-bold text-ink-900">Your document, decoded</h2>
      {impact ? (
        <ul className="mt-3 space-y-2.5 text-xs text-ink-700">
          <li className="flex items-center justify-between">
            <span>Items found</span>
            <span className="font-bold text-ink-900">{impact.total_items}</span>
          </li>
          <li className="flex items-center justify-between">
            <span>Verified &amp; traceable</span>
            <span className="font-bold text-brand-700">
              {impact.verified_items}/{impact.total_items}
            </span>
          </li>
          <li className="flex items-center justify-between">
            <span>Simplified into plain words</span>
            <span className="font-bold text-ink-900">{impact.simplification_coverage}%</span>
          </li>
          <li className="flex items-center justify-between">
            <span>Medical jargon terms</span>
            <span className="font-bold text-ink-900">{impact.jargon_count}</span>
          </li>
          {impact.jargon_terms.length > 0 && (
            <li className="rounded-xl bg-sand-50 p-2.5">
              <span className="text-[11px] font-semibold text-ink-500">Explained in your plan:</span>
              <div className="mt-1.5 flex flex-wrap gap-1">
                {impact.jargon_terms.slice(0, 8).map((term) => (
                  <span key={term} className="chip bg-white text-[10.5px] text-brand-700 ring-1 ring-brand-100">
                    {term}
                  </span>
                ))}
              </div>
            </li>
          )}
          {impact.open_flags > 0 && (
            <li className="rounded-xl bg-amber-50 p-2.5 text-[11px] font-semibold text-amber-800">
              {impact.open_flags} unclear detail{impact.open_flags === 1 ? "" : "s"} — never guessed.
            </li>
          )}
        </ul>
      ) : (
        <p className="mt-2 text-xs text-ink-500">Loading insights…</p>
      )}
    </div>
  );
}

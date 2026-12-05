import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { doctorApi, reviewApi } from "../../api/endpoints";
import type { DocumentSummary } from "../../api/types";
import { EmptyState, Skeleton } from "../../components/Loading";
import { StatusBadge } from "../../components/StatusBadge";

export function ReviewQueuePage() {
  const [docs, setDocs] = useState<(DocumentSummary & { patient_name?: string })[] | null>(null);
  const [profile, setProfile] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    reviewApi
      .queue()
      .then((res) => setDocs(res.documents))
      .catch(() => setDocs([]));
    doctorApi.me().then(setProfile).catch(() => setProfile(null));
  }, []);

  const verified = profile?.verification_status === "verified";

  return (
    <div className="space-y-6">
      <header>
        <p className="eyebrow">Doctor workspace</p>
        <h1 className="mt-1 text-3xl font-extrabold text-ink-900">Review queue</h1>
        <p className="mt-1 text-sm text-ink-500">
          Confirm or correct flagged details. Every action is attributed to you and audit-logged.
        </p>
      </header>

      {profile && !verified && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm text-amber-900">
          <p className="font-bold">Your medical registration is not verified yet</p>
          <p className="mt-1">
            A verified hospital admin must attest your affiliation, then a platform admin verifies your
            registration number. Until then you cannot see patient documents.
          </p>
          <Link to="/app/settings" className="btn-outline mt-3 !py-2 text-xs">
            Complete verification
          </Link>
        </div>
      )}

      {docs === null ? (
        <div className="space-y-3">
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
        </div>
      ) : docs.length === 0 ? (
        <EmptyState
          icon="🩺"
          title="Nothing to review"
          body="When a patient's document has an unclear detail for your hospital, it appears here with the exact source line."
        />
      ) : (
        <div className="space-y-3">
          {docs.map((doc) => (
            <article key={doc.id} className="card flex flex-col gap-3 p-5 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="truncate text-[15px] font-bold text-ink-900">{doc.filename}</p>
                  <StatusBadge status={doc.status} small />
                  {doc.open_flags > 0 && (
                    <span className="chip bg-amber-100 text-amber-800">
                      {doc.open_flags} open flag{doc.open_flags === 1 ? "" : "s"}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-ink-500">
                  {doc.patient_name} · {doc.hospital} ·{" "}
                  {doc.created_at ? new Date(doc.created_at).toLocaleString() : ""}
                </p>
              </div>
              <Link to={`/review/${doc.id}`} className="btn-primary shrink-0 !py-2 text-xs">
                {doc.open_flags > 0 ? "Review flags" : "Open document"}
              </Link>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

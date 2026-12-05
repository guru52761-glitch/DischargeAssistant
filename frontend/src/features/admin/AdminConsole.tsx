import { useCallback, useEffect, useState } from "react";
import { adminApi } from "../../api/endpoints";
import { ApiError } from "../../api/client";
import type { VerificationQueueItem } from "../../api/types";
import { Skeleton } from "../../components/Loading";

export function AdminConsole() {
  const [stats, setStats] = useState<Record<string, number> | null>(null);
  const [queue, setQueue] = useState<VerificationQueueItem[] | null>(null);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"pending" | "all">("pending");

  const load = useCallback(async () => {
    try {
      setStats(await adminApi.stats());
      setQueue(await adminApi.verifications());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the queue.");
      setQueue([]);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const decide = async (item: VerificationQueueItem, decision: "verified" | "rejected") => {
    setBusyId(item.id);
    setError(null);
    try {
      await adminApi.decide(item.id, decision, decision === "rejected" ? reasons[item.id] || "Documents did not match." : undefined);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the decision.");
    } finally {
      setBusyId(null);
    }
  };

  const visible = (queue || []).filter((item) =>
    filter === "pending" ? ["pending", "under_review"].includes(item.status) : true,
  );

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="eyebrow">Platform administration</p>
          <h1 className="mt-1 text-3xl font-extrabold text-ink-900">Verification queue</h1>
          <p className="mt-1 text-sm text-ink-500">
            Hospitals and doctors must be verified before they can touch patient data.
          </p>
        </div>
        <div className="flex gap-1 rounded-xl bg-white p-1 ring-1 ring-black/5">
          {(["pending", "all"] as const).map((value) => (
            <button
              key={value}
              onClick={() => setFilter(value)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold capitalize ${
                filter === value ? "bg-brand-700 text-white" : "text-ink-500"
              }`}
            >
              {value}
            </button>
          ))}
        </div>
      </header>

      {stats && (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {[
            ["Users", stats.users],
            ["Hospitals", stats.hospitals],
            ["Verified hospitals", stats.verified_hospitals],
            ["Doctors", stats.doctors],
            ["Verified doctors", stats.verified_doctors],
            ["Pending", stats.pending_verifications],
          ].map(([label, value]) => (
            <div key={String(label)} className="card px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-wide text-ink-500">{label}</dt>
              <dd className="mt-1 text-2xl font-extrabold text-ink-900">{value}</dd>
            </div>
          ))}
        </dl>
      )}

      {error && <p role="alert" className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}

      {queue === null ? (
        <Skeleton className="h-32" />
      ) : visible.length === 0 ? (
        <div className="card p-8 text-center text-sm text-ink-500">Nothing to review right now.</div>
      ) : (
        <div className="space-y-3">
          {visible.map((item) => (
            <article key={item.id} className="card p-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <span className={`chip ${item.subject_type === "hospital" ? "bg-sky-50 text-sky-700" : "bg-purple-50 text-purple-700"}`}>
                      {item.subject_type}
                    </span>
                    <span className={`chip ${["pending", "under_review"].includes(item.status) ? "bg-amber-50 text-amber-700" : item.status === "verified" ? "bg-emerald-50 text-emerald-700" : "bg-red-50 text-red-700"}`}>
                      {item.status}
                    </span>
                  </div>
                  <h2 className="mt-2 text-base font-bold text-ink-900">{item.subject_name}</h2>
                  <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-xs">
                    {Object.entries(item.details).map(([key, value]) => (
                      <div key={key} className="flex gap-1">
                        <dt className="font-semibold capitalize text-ink-500">{key.replace(/_/g, " ")}:</dt>
                        <dd className="truncate text-ink-900">{String(value ?? "—")}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
                {["pending", "under_review"].includes(item.status) && (
                  <div className="flex shrink-0 flex-col gap-2 sm:w-56">
                    <input
                      className="input !py-2 text-xs"
                      placeholder="Reason (required to reject)"
                      value={reasons[item.id] || ""}
                      onChange={(e) => setReasons((prev) => ({ ...prev, [item.id]: e.target.value }))}
                    />
                    <div className="flex gap-2">
                      <button className="btn-primary flex-1 !py-2 text-xs" disabled={busyId === item.id} onClick={() => decide(item, "verified")}>
                        Verify
                      </button>
                      <button className="btn-outline flex-1 !py-2 text-xs text-red-600" disabled={busyId === item.id} onClick={() => decide(item, "rejected")}>
                        Reject
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

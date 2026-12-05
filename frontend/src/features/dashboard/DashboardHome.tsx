import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { docsApi, pushApi } from "../../api/endpoints";
import type { Overview } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { EmptyState, Skeleton } from "../../components/Loading";
import { DocStatusCard } from "./DocStatusCard";
import { Disclaimer } from "../../components/Disclaimer";

export function DashboardHome() {
  const { user } = useAuth();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [loading, setLoading] = useState(true);
  const [pushMessage, setPushMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setOverview(await docsApi.overview());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [load]);

  const docs = overview?.documents || [];
  const latestReady = docs.find((d) => ["published", "verified", "needs_review"].includes(d.status));

  const enableReminders = async () => {
    try {
      const vapid = await pushApi.vapidKey();
      if (!vapid.enabled) {
        const test = await pushApi.test();
        setPushMessage(
          `In-app reminders are active on this device (${test.due_reminders} due now). Push notifications need VAPID keys configured on the server.`,
        );
        return;
      }
      if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
        setPushMessage("This browser does not support push notifications.");
        return;
      }
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        setPushMessage("Notifications were not allowed. You can enable them in your browser settings.");
        return;
      }
      const registration = await navigator.serviceWorker.register("/service-worker.js");
      const subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(vapid.public_key),
      });
      await pushApi.subscribe(subscription.toJSON() as PushSubscriptionJSON);
      setPushMessage("Reminders are on for this device.");
    } catch {
      setPushMessage("Could not enable reminders on this device.");
    }
  };

  return (
    <div className="space-y-8">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="eyebrow">Your recovery</p>
          <h1 className="mt-1 text-3xl font-extrabold text-ink-900">
            Hello, {overview?.patient.first_name || user?.first_name || user?.full_name?.split(" ")[0] || "there"}.
          </h1>
          <p className="mt-1 text-sm text-ink-500">
            Everything here comes from your discharge document and is checked against the source.
          </p>
        </div>
        <div className="flex gap-2">
          {latestReady && (
            <Link to={`/app/documents/${latestReady.id}`} className="btn-primary">
              Today's plan
            </Link>
          )}
          <Link to="/app/upload" className="btn-outline">
            Upload a document
          </Link>
        </div>
      </header>

      {overview?.upcoming_reminders?.length ? (
        <section aria-labelledby="reminders-title" className="card p-5">
          <div className="flex items-center justify-between">
            <h2 id="reminders-title" className="section-title">
              Coming up
            </h2>
            <button className="btn-ghost text-xs" onClick={enableReminders}>
              🔔 Enable reminders
            </button>
          </div>
          <ul className="mt-3 divide-y divide-black/5">
            {overview.upcoming_reminders.map((reminder) => (
              <li key={reminder.id} className="flex items-center justify-between py-2.5 text-sm">
                <span className="font-medium text-ink-900">
                  {reminder.type === "follow_up" ? "🩺 Follow-up" : "💊 Medicine reminder"}
                </span>
                <time className="text-xs font-semibold text-brand-700" dateTime={reminder.fire_at}>
                  {new Date(reminder.fire_at).toLocaleString(undefined, {
                    weekday: "short",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </time>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-ink-500">
            Notification text never contains medical details. Open the plan to see what it is.
          </p>
        </section>
      ) : null}

      {pushMessage && (
        <p role="status" className="rounded-xl bg-brand-50 px-4 py-3 text-sm font-medium text-brand-800">
          {pushMessage}
        </p>
      )}

      <section aria-labelledby="documents-title">
        <div className="mb-3 flex items-center justify-between">
          <h2 id="documents-title" className="section-title">
            Your documents
          </h2>
          <span className="text-xs text-ink-500">{docs.length} total</span>
        </div>
        {loading ? (
          <div className="grid gap-4 md:grid-cols-2">
            <Skeleton className="h-40" />
            <Skeleton className="h-40" />
          </div>
        ) : docs.length === 0 ? (
          <EmptyState
            icon="📄"
            title="No documents yet"
            body="Upload a discharge summary (PDF or photo) and we will build your plan. Only upload documents you are allowed to share."
            action={
              <Link to="/app/upload" className="btn-primary">
                Upload your discharge summary
              </Link>
            }
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {docs.map((doc) => (
              <DocStatusCard
                key={doc.id}
                doc={{
                  id: doc.id,
                  filename: doc.filename,
                  mime_type: "",
                  status: doc.status,
                  created_at: doc.created_at,
                  open_flags: 0,
                }}
              />
            ))}
          </div>
        )}
      </section>

      <section className="card flex flex-col gap-3 p-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="section-title">Ask about your document</h2>
          <p className="mt-1 text-sm text-ink-500">
            Type a question like “When do I take my tablets?”. Answers cite your document, or say it
            is not there. {overview?.voice_enabled ? "Voice is available inside your plan." : ""}
          </p>
        </div>
        {latestReady && (
          <Link to={`/app/documents/${latestReady.id}#ask`} className="btn-primary shrink-0">
            Ask a question
          </Link>
        )}
      </section>

      <Disclaimer />
    </div>
  );
}

function urlBase64ToUint8Array(base64String: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = window.atob(base64);
  const buffer = new ArrayBuffer(raw.length);
  const output = new Uint8Array(buffer);
  for (let i = 0; i < raw.length; i += 1) output[i] = raw.charCodeAt(i);
  return output;
}


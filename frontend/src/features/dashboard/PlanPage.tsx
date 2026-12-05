import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { docsApi } from "../../api/endpoints";
import type { Plan, PlanItem } from "../../api/types";
import { FullPageSpinner, Skeleton } from "../../components/Loading";
import { StatusBadge, isProcessing } from "../../components/StatusBadge";
import { Disclaimer } from "../../components/Disclaimer";
import { SourceDrawer } from "./SourceDrawer";
import { useAuth } from "../../auth/AuthContext";
import { AssistantPanel } from "../assistant/AssistantPanel";
import { ImpactPanel } from "./ImpactPanel";

const TABS = [
  { id: "today", label: "Today" },
  { id: "medicines", label: "Medicines" },
  { id: "followups", label: "Follow-ups" },
  { id: "advice", label: "Diet & activity" },
  { id: "summary", label: "Your stay" },
  { id: "ask", label: "Ask" },
] as const;

type TabId = (typeof TABS)[number]["id"];

export function PlanPage() {
  const { documentId = "" } = useParams();
  const { profile } = useAuth();
  const [plan, setPlan] = useState<Plan | null>(null);
  const [status, setStatus] = useState<string>("uploaded");
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>("today");
  const [sourceItem, setSourceItem] = useState<PlanItem | null>(null);

  const load = useCallback(async () => {
    try {
      const s = await docsApi.status(documentId);
      setStatus(s.status);
      if (["published", "verified", "needs_review", "archived"].includes(s.status)) {
        setPlan(await docsApi.plan(documentId));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load this document.");
    }
  }, [documentId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!isProcessing(status)) return;
    const timer = setInterval(load, 2500);
    return () => clearInterval(timer);
  }, [status, load]);

  useEffect(() => {
    if (window.location.hash === "#ask") setTab("ask");
  }, []);

  const allItems = useMemo(() => (plan ? [...plan.medications, ...plan.warning_signs, ...plan.precautions, ...plan.diet, ...plan.activity, ...plan.summary] : []), [plan]);

  if (error) {
    return (
      <div className="card mx-auto max-w-lg p-6 text-center">
        <p className="text-base font-bold text-ink-900">We could not open this document</p>
        <p className="mt-1 text-sm text-ink-500">{error}</p>
        <Link to="/app" className="btn-primary mt-4">
          Back to home
        </Link>
      </div>
    );
  }

  if (!plan) {
    if (isProcessing(status)) return <ProcessingView status={status} documentId={documentId} />;
    return <FullPageSpinner label="Opening your recovery plan…" />;
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <Link to="/app" className="text-xs font-semibold text-brand-700 hover:underline">
            ← All documents
          </Link>
          <h1 className="mt-2 text-3xl font-extrabold text-ink-900">Your recovery plan</h1>
          <p className="mt-1 text-sm text-ink-500">
            {plan.document.hospital || "Self upload"}
            {plan.document.discharge_date ? ` · Discharged ${new Date(plan.document.discharge_date).toLocaleDateString()}` : ""}
            {plan.document.page_count ? ` · ${plan.document.page_count} page${plan.document.page_count === 1 ? "" : "s"}` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge status={plan.document.status} />
          <a href="#ask" onClick={() => setTab("ask")} className="btn-primary !py-2 text-xs">
            Ask about this plan
          </a>
        </div>
      </header>

      {plan.warning_signs.length > 0 && (
        <section
          aria-labelledby="warn-title"
          className="rounded-2xl border border-warn-500/30 bg-gradient-to-br from-warn-50 to-white p-5 ring-1 ring-warn-500/10"
        >
          <div className="flex items-center gap-2">
            <span className="grid h-8 w-8 place-items-center rounded-xl bg-warn-500 text-white" aria-hidden="true">
              !
            </span>
            <h2 id="warn-title" className="text-lg font-extrabold text-warn-700">
              When to get help
            </h2>
          </div>
          <ul className="mt-3 space-y-2">
            {plan.warning_signs.map((item) => (
              <li key={item.id} className="flex items-start gap-2 text-[15px] font-medium leading-relaxed text-warn-700">
                <span aria-hidden="true" className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-warn-500" />
                <button className="text-left hover:underline" onClick={() => setSourceItem(item)}>
                  {item.text}
                </button>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs font-semibold text-warn-700">
            In an emergency, call 108 (India) or your local emergency number now.
          </p>
        </section>
      )}

      {plan.unclear.length > 0 && (
        <section aria-labelledby="unclear-title" className="card border border-amber-200/70 p-5">
          <h2 id="unclear-title" className="section-title">
            ⚠ A few details are unclear
          </h2>
          <p className="mt-1 text-sm text-ink-500">
            We did not guess these. Your care team can confirm them.
          </p>
          <ul className="mt-3 space-y-2">
            {plan.unclear.map((item) => (
              <li key={item.id} className="rounded-xl bg-amber-50/70 px-3 py-2 text-sm text-amber-900">
                <span className="font-semibold">{item.label}.</span> This detail is unclear in your
                document. Please confirm with your care team.
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0">
          <nav className="scroll-thin -mx-1 mb-4 flex gap-1 overflow-x-auto pb-1" aria-label="Plan sections">
            {TABS.map((t) => (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                aria-current={tab === t.id ? "page" : undefined}
                className={`whitespace-nowrap rounded-xl px-3.5 py-2 text-sm font-semibold transition ${
                  tab === t.id ? "bg-brand-700 text-white" : "bg-white text-ink-500 ring-1 ring-black/5 hover:text-ink-900"
                }`}
              >
                {t.label}
              </button>
            ))}
          </nav>

          {tab === "today" && <TodayTab plan={plan} onSource={setSourceItem} />}
          {tab === "medicines" && <MedicinesTab plan={plan} onSource={setSourceItem} />}
          {tab === "followups" && <FollowUpsTab plan={plan} onSource={setSourceItem} />}
          {tab === "advice" && <AdviceTab plan={plan} onSource={setSourceItem} />}
          {tab === "summary" && <SummaryTab plan={plan} onSource={setSourceItem} />}
          {tab === "ask" && (
            <div id="ask">
              <AssistantPanel documentId={documentId} voiceEnabled={Boolean(profile?.voice_enabled)} />
            </div>
          )}
        </div>

        <aside className="space-y-4">
          <ImpactPanel documentId={documentId} />
          <div className="card p-5">
            <h2 className="text-sm font-bold text-ink-900">How this was checked</h2>
            <ul className="mt-2 space-y-2 text-xs leading-relaxed text-ink-500">
              <li>✓ Every item links to the exact page and characters.</li>
              <li>✓ Numbers in the plain text must appear in the source.</li>
              <li>✓ Unclear or conflicting details are flagged, not filled in.</li>
              <li>✓ A verified doctor can confirm flagged items.</li>
            </ul>
            <button
              className="btn-outline mt-3 w-full !py-2 text-xs"
              onClick={() => allItems[0] && setSourceItem(allItems[0])}
              disabled={!allItems.length}
            >
              View the original document text
            </button>
          </div>
          <Disclaimer />
        </aside>
      </div>

      <SourceDrawer documentId={documentId} item={sourceItem} onClose={() => setSourceItem(null)} />
    </div>
  );
}

function ProcessingView({ status, documentId }: { status: string; documentId: string }) {
  const stages = [
    ["Reading the document", "extracting_text"],
    ["Extracting medicines and instructions", "extracting"],
    ["Organizing and simplifying", "organizing"],
    ["Checking everything against the source", "verifying"],
  ];
  const current = stages.findIndex(([_, key]) => key === status);
  return (
    <div className="mx-auto max-w-xl space-y-4 py-8">
      <div className="card p-6">
        <StatusBadge status={status} />
        <h1 className="mt-3 text-2xl font-extrabold text-ink-900">Building your recovery plan</h1>
        <p className="mt-1 text-sm text-ink-500">This usually takes a few seconds with a clear PDF.</p>
        <ul className="mt-5 space-y-3">
          {stages.map(([label, key], index) => (
            <li key={key} className="flex items-center gap-3 text-sm">
              <span
                className={`grid h-6 w-6 place-items-center rounded-full text-xs font-bold ${
                  current > index ? "bg-brand-100 text-brand-700" : current === index ? "bg-sky-100 text-sky-700" : "bg-black/5 text-ink-500"
                }`}
              >
                {current > index ? "✓" : index + 1}
              </span>
              <span className={current === index ? "font-semibold text-ink-900" : "text-ink-500"}>{label}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="flex items-center justify-between text-xs text-ink-500">
        <span>Document ID {documentId.slice(0, 8)}…</span>
        <Link to="/app" className="font-semibold text-brand-700 hover:underline">
          Back to home
        </Link>
      </div>
    </div>
  );
}

function SourceChip({ item, onSource }: { item: PlanItem; onSource: (i: PlanItem) => void }) {
  if (!item.source) return null;
  return (
    <button
      onClick={() => onSource(item)}
      className="chip bg-white text-[10.5px] text-brand-700 ring-1 ring-brand-100 hover:bg-brand-50"
      title="See the exact line in your document"
    >
      p{item.source.page_number} · source
    </button>
  );
}

function TodayTab({ plan, onSource }: { plan: Plan; onSource: (i: PlanItem) => void }) {
  const byId = useMemo(() => new Map(plan.medications.map((m) => [m.id, m])), [plan.medications]);
  const slotGroups = useMemo(() => {
    const groups: Record<string, typeof plan.today_schedule> = {};
    for (const slot of plan.today_schedule) {
      groups[slot.slot] = groups[slot.slot] || [];
      groups[slot.slot].push(slot);
    }
    return groups;
  }, [plan.today_schedule]);

  if (!plan.today_schedule.length) {
    return (
      <div className="card p-5">
        <h2 className="section-title">No scheduled medicines today</h2>
        <p className="mt-1 text-sm text-ink-500">
          Your document may not list a timed schedule. Check the Medicines tab for what was written.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {Object.entries(slotGroups).map(([slot, entries]) => (
        <section key={slot} className="card p-5">
          <div className="flex items-center justify-between">
            <h2 className="section-title capitalize">{slot}</h2>
            <span className="text-xs font-semibold text-ink-500">{entries[0]?.time}</span>
          </div>
          <ul className="mt-3 space-y-2">
            {entries.map((entry) => {
              const item = byId.get(entry.item_id);
              return (
                <li key={`${entry.item_id}-${entry.time}`} className="flex items-start gap-3 rounded-xl bg-sand-50 p-3 ring-1 ring-black/5">
                  <span className="rounded-lg bg-white px-2 py-1 text-[11px] font-bold text-brand-700 ring-1 ring-brand-100">
                    {entry.time}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-bold text-ink-900">{entry.name}</p>
                    <p className="text-xs text-ink-500">{entry.text}</p>
                  </div>
                  {item && <SourceChip item={item} onSource={onSource} />}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}

function MedicinesTab({ plan, onSource }: { plan: Plan; onSource: (i: PlanItem) => void }) {
  return (
    <div className="space-y-3">
      {plan.medications.map((item) => (
        <article key={item.id} className="card p-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-base font-extrabold text-ink-900">{item.medication?.name}</h2>
              <p className="mt-0.5 text-xs font-medium text-ink-500">
                {[item.medication?.strength, item.medication?.dose, item.medication?.route].filter(Boolean).join(" · ") || "Details as written"}
              </p>
            </div>
            <SourceChip item={item} onSource={onSource} />
          </div>
          <p className="mt-3 text-[15px] leading-relaxed text-ink-900">{item.text}</p>
          <dl className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
            <div className="rounded-lg bg-sand-50 px-2.5 py-2">
              <dt className="font-semibold text-ink-500">Frequency</dt>
              <dd className="mt-0.5 font-bold text-ink-900">{item.medication?.frequency_text || "Not stated"}</dd>
            </div>
            <div className="rounded-lg bg-sand-50 px-2.5 py-2">
              <dt className="font-semibold text-ink-500">Duration</dt>
              <dd className="mt-0.5 font-bold text-ink-900">{item.medication?.duration_text || "Not stated"}</dd>
            </div>
            <div className="rounded-lg bg-sand-50 px-2.5 py-2">
              <dt className="font-semibold text-ink-500">Food</dt>
              <dd className="mt-0.5 font-bold text-ink-900">
                {item.medication?.with_food === true ? "After food" : item.medication?.with_food === false ? "Before food" : "Not stated"}
              </dd>
            </div>
            <div className="rounded-lg bg-sand-50 px-2.5 py-2">
              <dt className="font-semibold text-ink-500">Times</dt>
              <dd className="mt-0.5 font-bold text-ink-900">
                {item.medication?.schedule.length
                  ? item.medication.schedule.map((s) => s.time).join(", ")
                  : "Only if needed"}
              </dd>
            </div>
          </dl>
          {item.medication?.schedule.length ? (
            <p className="mt-2 text-[11px] text-ink-500">
              Times follow a documented mapping rule ({item.medication.schedule[0].rule}) — not a guess
              by the assistant.
            </p>
          ) : null}
        </article>
      ))}
      {plan.medications.length === 0 && (
        <div className="card p-5 text-sm text-ink-500">No medicines were found in this document.</div>
      )}
    </div>
  );
}

function FollowUpsTab({ plan, onSource }: { plan: Plan; onSource: (i: PlanItem) => void }) {
  return (
    <div className="space-y-3">
      {plan.follow_ups.map((item) => (
        <article key={item.id} className="card p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-ink-900">🩺 Follow-up</h2>
              <p className="mt-1 text-[15px] text-ink-900">{item.text}</p>
              <p className="mt-2 text-xs font-semibold text-brand-700">
                {item.follow_up?.scheduled_date
                  ? new Date(item.follow_up.scheduled_date).toLocaleDateString(undefined, {
                      weekday: "long",
                      day: "numeric",
                      month: "long",
                      year: "numeric",
                    })
                  : item.follow_up?.relative_text || "Date not stated"}
              </p>
            </div>
            <SourceChip item={item} onSource={onSource} />
          </div>
        </article>
      ))}
      {plan.follow_ups.length === 0 && (
        <div className="card p-5 text-sm text-ink-500">No follow-up was written in this document.</div>
      )}
    </div>
  );
}

function AdviceTab({ plan, onSource }: { plan: Plan; onSource: (i: PlanItem) => void }) {
  const groups = [
    { title: "Diet", icon: "🥣", items: plan.diet },
    { title: "Activity", icon: "🚶", items: plan.activity },
    { title: "Precautions", icon: "🛡️", items: plan.precautions },
  ];
  return (
    <div className="space-y-4">
      {groups.map((group) => (
        <section key={group.title} className="card p-5">
          <h2 className="section-title">
            {group.icon} {group.title}
          </h2>
          {group.items.length ? (
            <ul className="mt-3 space-y-2">
              {group.items.map((item) => (
                <li key={item.id} className="flex items-start justify-between gap-2 rounded-xl bg-sand-50 px-3 py-2.5">
                  <p className="text-[15px] leading-relaxed text-ink-900">{item.text}</p>
                  <SourceChip item={item} onSource={onSource} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-ink-500">Nothing was written in this section.</p>
          )}
        </section>
      ))}
    </div>
  );
}

function SummaryTab({ plan, onSource }: { plan: Plan; onSource: (i: PlanItem) => void }) {
  return (
    <div className="card p-5">
      <h2 className="section-title">Your stay, in simple words</h2>
      {plan.summary.length ? (
        <ul className="mt-3 space-y-3">
          {plan.summary.map((item) => (
            <li key={item.id} className="flex items-start justify-between gap-2">
              <div>
                <p className="text-[15px] leading-relaxed text-ink-900">{item.text}</p>
                <p className="mt-1 text-xs text-ink-500">Original: {item.raw_text}</p>
              </div>
              <SourceChip item={item} onSource={onSource} />
            </li>
          ))}
        </ul>
      ) : (
        <Skeleton className="mt-3 h-20" />
      )}
    </div>
  );
}

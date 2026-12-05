import { Link } from "react-router-dom";
import { Logo } from "../../components/Logo";
import { Disclaimer } from "../../components/Disclaimer";
import { useAuth, homeForRole } from "../../auth/AuthContext";

const STEPS = [
  { n: "01", title: "Upload", body: "Add your discharge summary as a PDF or a photo." },
  { n: "02", title: "Read", body: "Every page is read — typed PDFs and scanned images." },
  { n: "03", title: "Understand", body: "Medicines, follow-ups, diet and warning signs are identified." },
  { n: "04", title: "Verify", body: "Each detail is checked against the original page. Unclear items are flagged, not guessed." },
  { n: "05", title: "Act", body: "A daily plan, reminders, and an assistant that answers only from your document." },
];

export function LandingPage() {
  const { user } = useAuth();
  return (
    <div className="min-h-screen overflow-hidden bg-sand-50">
      <div className="pointer-events-none absolute inset-x-0 top-0 -z-0 h-[520px] bg-gradient-to-b from-brand-50 via-sand-50 to-sand-50" />
      <header className="relative z-10 mx-auto flex max-w-6xl items-center justify-between px-4 py-5 sm:px-6">
        <Logo />
        <nav className="flex items-center gap-2">
          {user ? (
            <Link to={homeForRole(user.role)} className="btn-primary">
              Open dashboard
            </Link>
          ) : (
            <>
              <Link to="/login" className="btn-ghost">
                Sign in
              </Link>
              <Link to="/register" className="btn-primary">
                Get started
              </Link>
            </>
          )}
        </nav>
      </header>

      <section className="relative z-10 mx-auto grid max-w-6xl gap-12 px-4 pb-16 pt-10 sm:px-6 lg:grid-cols-[1.05fr_.95fr] lg:pt-16">
        <div className="animate-rise">
          <p className="eyebrow">Hospital discharge, made usable</p>
          <h1 className="mt-3 text-4xl font-extrabold leading-[1.08] text-ink-900 sm:text-5xl">
            Your discharge summary,
            <br />
            turned into a{" "}
            <span className="relative whitespace-nowrap text-brand-700">
              clear recovery plan
              <svg className="absolute -bottom-1 left-0 w-full" viewBox="0 0 300 10" aria-hidden="true">
                <path d="M2 7c70-6 160-6 296-2" stroke="#aed9cc" strokeWidth="4" strokeLinecap="round" fill="none" />
              </svg>
            </span>
            .
          </h1>
          <p className="mt-5 max-w-xl text-[17px] leading-relaxed text-ink-700">
            Medicines with real timings, follow-up dates, diet and activity advice, and the warning
            signs that matter — every item linked back to the exact line in your original document.
          </p>

          <div className="mt-7 flex flex-wrap items-center gap-3">
            <Link to={user ? homeForRole(user.role) : "/register"} className="btn-primary !px-5 !py-3 text-[15px]">
              Create a free account
            </Link>
            <Link to="/login" className="btn-outline !px-5 !py-3 text-[15px]">
              Try a demo account
            </Link>
          </div>

          <dl className="mt-10 grid max-w-xl grid-cols-3 gap-4">
            {[
              ["5", "specialist agents"],
              ["100%", "items linked to source"],
              ["0", "details guessed"],
            ].map(([value, label]) => (
              <div key={label} className="card px-4 py-3">
                <dt className="text-2xl font-extrabold text-brand-700">{value}</dt>
                <dd className="mt-0.5 text-xs font-medium text-ink-500">{label}</dd>
              </div>
            ))}
          </dl>
        </div>

        <div className="relative animate-rise" style={{ animationDelay: "80ms" }}>
          <div className="absolute -right-10 -top-10 h-40 w-40 rounded-full bg-brand-100/70 blur-2xl" />
          <div className="card relative overflow-hidden p-5">
            <div className="flex items-center justify-between border-b border-black/5 pb-3">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-ink-500">Recovery plan</p>
                <p className="text-sm font-bold text-ink-900">Discharged 05 Dec · 4 medicines</p>
              </div>
              <span className="chip bg-brand-100 text-brand-800">Verified</span>
            </div>
            <div className="mt-4 space-y-3">
              <div className="rounded-xl border border-amber-200 bg-warn-50 p-3">
                <p className="text-[11px] font-bold uppercase tracking-wide text-warn-700">When to get help</p>
                <p className="mt-1 text-sm font-medium text-warn-700">
                  Blood in stool, severe pain, continuous vomiting → call 108 or go to emergency.
                </p>
              </div>
              {[
                ["08:00", "Paracetamol 500 mg · after food", "5 days"],
                ["14:00", "Ondansetron 4 mg · before food", "3 days"],
                ["21:00", "Pantoprazole 40 mg · once a day", "7 days"],
              ].map(([time, name, duration]) => (
                <div key={time} className="flex items-center gap-3 rounded-xl bg-sand-50 p-3 ring-1 ring-black/5">
                  <span className="rounded-lg bg-white px-2 py-1 text-xs font-bold text-brand-700 ring-1 ring-brand-100">
                    {time}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-ink-900">{name}</p>
                    <p className="text-xs text-ink-500">Original text on tap · {duration}</p>
                  </div>
                </div>
              ))}
              <div className="rounded-xl border border-dashed border-black/10 p-3">
                <p className="text-xs font-semibold text-ink-500">⚠ One detail is unclear</p>
                <p className="mt-0.5 text-sm text-ink-700">This detail is unclear in your document. Please confirm with your care team.</p>
              </div>
            </div>
          </div>
          <div className="mt-3 flex justify-end">
            <span className="chip bg-white text-ink-500 shadow-sm ring-1 ring-black/5">Source page 1 · line 12</span>
          </div>
        </div>
      </section>

      <section className="relative z-10 bg-white/70 py-14">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <p className="eyebrow">How it works</p>
          <h2 className="mt-2 text-2xl font-extrabold text-ink-900 sm:text-3xl">Five steps. One verified result.</h2>
          <ol className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {STEPS.map((step) => (
              <li key={step.n} className="card h-full p-5">
                <span className="text-xs font-extrabold tracking-widest text-brand-500">{step.n}</span>
                <p className="mt-2 text-base font-bold text-ink-900">{step.title}</p>
                <p className="mt-1 text-sm leading-relaxed text-ink-500">{step.body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="relative z-10 mx-auto max-w-6xl px-4 py-14 sm:px-6">
        <div className="grid gap-4 md:grid-cols-3">
          {[
            ["Not a chatbot", "The control loop checks every output against the source. Unclear details are flagged for a doctor, never filled in."],
            ["Ask, in words you know", "Type or speak a question. Answers cite the exact items from your document — or say it isn't there."],
            ["Built for safety first", "Warning signs always show first. Emergency language escalates immediately. Your data stays encrypted."],
          ].map(([title, body]) => (
            <div key={title} className="card p-6">
              <h3 className="text-base font-bold text-ink-900">{title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-ink-700">{body}</p>
            </div>
          ))}
        </div>
        <div className="mt-10 flex flex-col items-center gap-4 rounded-3xl bg-brand-800 px-6 py-10 text-center text-brand-50">
          <h2 className="max-w-2xl text-2xl font-extrabold text-white sm:text-3xl">
            Simplifying healthcare, one discharge at a time.
          </h2>
          <p className="max-w-xl text-sm text-brand-100">
            Built for IGNITE 2.0 · Track 02 LOKI · PES College of Engineering, Mandya. Demonstration
            platform using synthetic discharge documents only.
          </p>
          <Link to="/register" className="btn bg-white !px-5 !py-3 text-brand-800 hover:bg-brand-50">
            Start now
          </Link>
        </div>
      </section>

      <footer className="border-t border-black/5 bg-white/60 py-6">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 sm:px-6 md:flex-row md:items-center md:justify-between">
          <Disclaimer />
          <p className="text-xs text-ink-500">© 2026 Discharge Assistant AI · Proposed platform</p>
        </div>
      </footer>
    </div>
  );
}

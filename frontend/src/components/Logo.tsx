import { Link } from "react-router-dom";

export function Logo({ to = "/", compact = false }: { to?: string; compact?: boolean }) {
  return (
    <Link to={to} className="group inline-flex items-center gap-2.5" aria-label="Discharge Assistant AI — home">
      <span className="grid h-9 w-9 place-items-center rounded-xl bg-brand-700 text-white shadow-sm transition group-hover:bg-brand-800">
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" aria-hidden="true">
          <path d="M9 4.5h6a2 2 0 0 1 2 2v13l-5-3-5 3v-13a2 2 0 0 1 2-2Z" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
          <path d="M12 8v5M9.5 10.5h5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
        </svg>
      </span>
      {!compact && (
        <span className="leading-tight">
          <span className="block text-[15px] font-bold tracking-tight text-ink-900">Discharge Assistant</span>
          <span className="block text-[11px] font-semibold uppercase tracking-[0.16em] text-brand-600">AI</span>
        </span>
      )}
    </Link>
  );
}

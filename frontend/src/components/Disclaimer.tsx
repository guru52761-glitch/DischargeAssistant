/** Required on every patient-facing assistant surface (CLAUDE.md §4.2 rule 7). */
export const DISCLAIMER_TEXT =
  "This assistant explains your discharge document. It does not replace your doctor.";

export function Disclaimer({ className = "" }: { className?: string }) {
  return (
    <p className={`flex items-start gap-2 text-xs leading-relaxed text-ink-500 ${className}`}>
      <span aria-hidden="true" className="mt-0.5">
        ⓘ
      </span>
      <span>{DISCLAIMER_TEXT}</span>
    </p>
  );
}

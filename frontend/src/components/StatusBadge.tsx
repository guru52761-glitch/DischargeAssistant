import type { DocStatus } from "../api/types";

export const STATUS_LABELS: Record<string, string> = {
  uploaded: "Uploaded",
  extracting_text: "Reading the document",
  extracting: "Finding what matters",
  organizing: "Organizing your plan",
  simplifying: "Simplifying the words",
  verifying: "Checking against the source",
  needs_review: "Needs review",
  verified: "Verified",
  published: "Ready for you",
  failed: "Processing failed",
  rejected: "Could not read",
  archived: "Archived",
};

const STATUS_STYLES: Record<string, string> = {
  uploaded: "bg-sky-50 text-sky-700",
  extracting_text: "bg-sky-50 text-sky-700",
  extracting: "bg-sky-50 text-sky-700",
  organizing: "bg-sky-50 text-sky-700",
  simplifying: "bg-sky-50 text-sky-700",
  verifying: "bg-indigo-50 text-indigo-700",
  needs_review: "bg-amber-50 text-amber-700",
  verified: "bg-emerald-50 text-emerald-700",
  published: "bg-brand-100 text-brand-800",
  failed: "bg-red-50 text-red-700",
  rejected: "bg-red-50 text-red-700",
  archived: "bg-black/5 text-ink-500",
};

export const PROCESSING: DocStatus[] = [
  "uploaded",
  "extracting_text",
  "extracting",
  "organizing",
  "simplifying",
  "verifying",
];

export function StatusBadge({ status, small }: { status: DocStatus | string; small?: boolean }) {
  const processing = PROCESSING.includes(status as DocStatus);
  return (
    <span className={`chip ${STATUS_STYLES[status] || "bg-black/5 text-ink-700"} ${small ? "text-[11px]" : ""}`}>
      {processing && <span className="h-1.5 w-1.5 animate-pulse-dot rounded-full bg-current" />}
      {STATUS_LABELS[status] || status}
    </span>
  );
}

export function isProcessing(status: string): boolean {
  return PROCESSING.includes(status as DocStatus);
}

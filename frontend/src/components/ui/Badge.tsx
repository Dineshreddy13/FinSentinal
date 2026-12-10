import type { ReactNode } from "react";

type BadgeTone =
  | "navy"
  | "slate"
  | "positive"
  | "negative"
  | "neutral"
  | "amber"
  | "outline";

const TONE_CLASSES: Record<BadgeTone, string> = {
  navy: "border-[#0F2942]/20 bg-[#0F2942]/8 text-[#0F2942]",
  slate: "border-slate-200 bg-slate-100 text-slate-700",
  positive: "border-emerald-200 bg-emerald-50 text-emerald-800",
  negative: "border-rose-200 bg-rose-50 text-rose-800",
  neutral: "border-slate-300 bg-slate-100 text-slate-700",
  amber: "border-amber-200 bg-amber-50 text-amber-800",
  outline: "border-slate-200 bg-white text-slate-600",
};

export function Badge({
  children,
  tone = "slate",
  className = "",
}: {
  children: ReactNode;
  tone?: BadgeTone;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium leading-5 ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function SentimentLabelBadge({
  status,
  predictedLabel,
}: {
  status: string;
  predictedLabel: string | null;
}) {
  if (status !== "scored" || !predictedLabel) {
    return <Badge tone="amber">Skipped — No Prediction</Badge>;
  }
  const normalized = predictedLabel.toLowerCase();
  if (normalized === "positive") return <Badge tone="positive">Positive</Badge>;
  if (normalized === "negative") return <Badge tone="negative">Negative</Badge>;
  if (normalized === "neutral") return <Badge tone="neutral">Neutral</Badge>;
  return <Badge tone="slate">{predictedLabel}</Badge>;
}

export function ResolutionStatusBadge({ status }: { status: string }) {
  const norm = status.toLowerCase();
  if (norm === "resolved") return <Badge tone="positive">Resolved</Badge>;
  if (norm === "ambiguous" || norm === "mixed") return <Badge tone="amber">Ambiguous</Badge>;
  return <Badge tone="slate">{status}</Badge>;
}

export function ProcessStatusBadge({ status }: { status: string }) {
  const norm = status.toLowerCase();
  if (norm === "ok" || norm === "scored" || norm === "processed" || norm === "succeeded") {
    return <Badge tone="positive">{status}</Badge>;
  }
  if (norm === "failed" || norm === "error" || norm === "degraded") {
    return <Badge tone="negative">{status}</Badge>;
  }
  if (norm.startsWith("skipped")) {
    return <Badge tone="amber">{status}</Badge>;
  }
  return <Badge tone="slate">{status}</Badge>;
}

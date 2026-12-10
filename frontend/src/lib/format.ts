const IST_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const IST_DATE_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "2-digit",
  month: "short",
  year: "numeric",
});

export function formatIstDateTime(isoUtc: string | null | undefined): string {
  if (!isoUtc) return "Unavailable";
  const parsed = new Date(isoUtc);
  if (Number.isNaN(parsed.getTime())) return "Invalid timestamp";
  return `${IST_FORMATTER.format(parsed)} IST`;
}

export function formatIstDate(isoUtc: string | null | undefined): string {
  if (!isoUtc) return "Unavailable";
  const parsed = new Date(isoUtc);
  if (Number.isNaN(parsed.getTime())) return "Invalid timestamp";
  return `${IST_DATE_FORMATTER.format(parsed)} IST`;
}

export function formatConfidence(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(1)}%`;
}

export function formatProbability(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
}

export function humanizeToken(raw: string | null | undefined): string {
  if (!raw) return "Unknown";
  return raw
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function truncateText(text: string | null | undefined, maxLen = 180): string {
  if (!text) return "";
  if (text.length <= maxLen) return text;
  return `${text.slice(0, maxLen).trimEnd()}…`;
}

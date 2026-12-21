/** Dates from the API are UTC ("...Z"); people see their own time zone. */

const dateTime = new Intl.DateTimeFormat(undefined, {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const dayMonth = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" });
const time = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });

export const formatDateTime = (iso: string) => dateTime.format(new Date(iso));

/** "Today, 14:05", "Yesterday, 09:12", or "12 Dec". */
export function formatWhen(iso: string): string {
  const date = new Date(iso);
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return `Today, ${time.format(date)}`;
  if (date.toDateString() === yesterday.toDateString()) return `Yesterday, ${time.format(date)}`;
  const sameYear = date.getFullYear() === today.getFullYear();
  return sameYear ? dayMonth.format(date) : dateTime.format(date).split(",")[0];
}

export function initials(name: string): string {
  const parts = name.replace(/\(.*?\)/g, "").trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? (parts.at(-1)?.[0] ?? "") : "")).toUpperCase() || "?";
}

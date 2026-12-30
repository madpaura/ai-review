// Numbers, sizes and times as people read them.

export const capitalize = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text);

/** "1 review", "2 reviews". */
export const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;

export const dollars = (amount) => "$" + amount.toFixed(2);

export const percent = (part, whole) => Math.round((100 * part) / whole);

export const fileSize = (bytes) =>
  Math.abs(bytes) >= 1024 ? `${(bytes / 1024).toFixed(1)} KB` : `${bytes} B`;

export function duration(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  return seconds < 90 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`;
}

/** The server sends UTC times without a zone. */
export const parseTime = (time) => new Date(time + "Z");

export function dateAndTime(time) {
  if (!time) return "";
  return parseTime(time).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const clockTime = (time) =>
  parseTime(time).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });

export const fullDate = (time) =>
  parseTime(time).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

export const shortDate = (date) =>
  date.toLocaleDateString(undefined, { day: "numeric", month: "short" });

/** A calendar day such as "2026-12-30". Noon keeps it the same day in most time zones. */
export const shortDay = (day) => shortDate(new Date(day + "T12:00:00Z"));

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** "now", "5m", "3h", "2d", then the date. */
export function age(time) {
  const seconds = (Date.now() - parseTime(time)) / 1000;
  if (seconds < MINUTE) return "now";
  if (seconds < HOUR) return `${Math.floor(seconds / MINUTE)}m`;
  if (seconds < DAY) return `${Math.floor(seconds / HOUR)}h`;
  if (seconds < 7 * DAY) return `${Math.floor(seconds / DAY)}d`;
  return shortDate(parseTime(time));
}

/** "Today", "Yesterday", a weekday, then coarser. For headings above a list. */
export function dayHeading(time) {
  const midnight = (date) => new Date(date).setHours(0, 0, 0, 0);
  const date = parseTime(time);
  const daysAgo = Math.round((midnight(Date.now()) - midnight(date)) / (DAY * 1000));
  if (daysAgo <= 0) return "Today";
  if (daysAgo === 1) return "Yesterday";
  if (daysAgo < 7) return date.toLocaleDateString(undefined, { weekday: "long" });
  if (daysAgo < 31) return "Earlier this month";
  return date.toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

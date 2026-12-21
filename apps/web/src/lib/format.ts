const intFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const compactFormat = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

export const formatInt = (value: number) => intFormat.format(value);
export const formatCompact = (value: number) => compactFormat.format(value);

/** "2016-09-04" to "Sep 2016". Dates are plain calendar dates, so no time zone shift applies. */
export function formatMonthYear(iso: string) {
  const [year, month] = iso.split("-").map(Number);
  if (!year || !month) return iso;
  return new Date(Date.UTC(year, month - 1, 1)).toLocaleDateString("en-US", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function formatLongDate(iso: string) {
  const [year, month, day] = iso.split("-").map(Number);
  if (!year || !month || !day) return iso;
  return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString("en-US", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}

export const readingMinutes = (words: number) => Math.max(1, Math.round(words / 220));

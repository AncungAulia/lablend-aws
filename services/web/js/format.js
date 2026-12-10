// All display formatting lives here, never inline in rendering code.

const dateFmt = new Intl.DateTimeFormat("id-ID", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC", // date-only values (YYYY-MM-DD) are calendar dates, not instants
});

/** "2026-12-12" -> "12 Des 2026". Empty -> "-". */
export function formatDate(isoDate) {
  if (!isoDate) return "-";
  const d = new Date(`${isoDate}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? "-" : dateFmt.format(d);
}

/** Today's calendar date in Jakarta as YYYY-MM-DD. */
export function todayJakarta() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jakarta" }).format(new Date());
}

/** YYYY-MM-DD n days after today (Jakarta). */
export function daysFromToday(n) {
  const d = new Date(`${todayJakarta()}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

export const EQUIPMENT_STATUS = {
  AVAILABLE: { label: "Tersedia", tone: "success" },
  BORROWED: { label: "Dipinjam", tone: "warning" },
  MAINTENANCE: { label: "Perawatan", tone: "neutral" },
};

export const LOAN_STATUS = {
  BORROWED: { label: "Dipinjam", tone: "warning" },
  OVERDUE: { label: "Terlambat", tone: "danger" },
  RETURNED: { label: "Dikembalikan", tone: "success" },
};

/** A borrowed loan past its due date is shown as late even before staff mark it. */
export function loanDisplayStatus(loan) {
  if (loan.status === "BORROWED" && loan.dueDate < todayJakarta()) return LOAN_STATUS.OVERDUE;
  return LOAN_STATUS[loan.status] ?? { label: loan.status, tone: "neutral" };
}

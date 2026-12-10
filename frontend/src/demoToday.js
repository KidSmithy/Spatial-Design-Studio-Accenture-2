// The day the dashboard treats as today. For the demo the Lead RTO is on site on 15 Dec 2026 (Zone 4, Week 11),
// so AI flags from earlier weeks that nobody reviewed show as overdue. Override with VITE_DEMO_TODAY in
// frontend/.env.local (YYYY-MM-DD), or set it to "off" to use the real date. The bot has the same setting
// (DEMO_TODAY in the backend .env).
const RAW = (import.meta.env.VITE_DEMO_TODAY ?? '2026-12-15').trim();

export const DEMO_TODAY = RAW && RAW !== 'off' ? RAW : null;

/** Today, as a Date at noon (so date comparisons are not thrown by time zones). */
export function siteToday() {
  return DEMO_TODAY ? new Date(`${DEMO_TODAY}T12:00:00`) : new Date();
}

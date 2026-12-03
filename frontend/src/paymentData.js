/**
 * Mock contractor payment data for the "Monthly claim" section.
 *
 * Swap this module for real data later: the shape below is all that
 * paymentModel.js needs. Camera percentages are cumulative % complete for
 * each priced task at the end of that week.
 */

export const CONTRACT = {
  value: 1_200_000, // S$, clearance contract total
  retentionRate: 0.05, // held back from verified work for defects
  matchTolerancePts: 3, // claimed vs camera gap allowed before "Check site"
  responseDays: 21, // days after submission the RTO must respond
  tasks: [
    { id: 'structure', label: 'Structure clearance', price: 720_000 },
    { id: 'debris', label: 'Debris / scraping', price: 480_000 },
  ],
};

export const MONTHLY_CLAIM = {
  month: '2025-10', // calendar month the claim covers
  submittedOn: '2025-10-31',
  // Camera reading at the start of the month (the last reading before week 1)
  startOfMonth: { date: '2025-09-30', pct: { structure: 60, debris: 40 } },
  // Weekly camera readings inside the month (dates match the dashboard timeline)
  weeks: [
    { week: 1, date: '2025-10-01', pct: { structure: 67, debris: 46 } },
    { week: 2, date: '2025-10-08', pct: { structure: 75, debris: 55 } },
    { week: 3, date: '2025-10-15', pct: { structure: 81, debris: 65 } },
    { week: 4, date: '2025-10-22', pct: { structure: 90, debris: 72 } },
    { week: 5, date: '2025-10-29', pct: { structure: 95, debris: 80 } },
  ],
  // Contractor's claimed % complete at the end of the month
  claimedEndPct: { structure: 95, debris: 90 },
};

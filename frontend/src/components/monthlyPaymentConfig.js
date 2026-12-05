/**
 * Contract prices for the Monthly payment section.
 *
 * The weekly scans (GET /api/timeline → milestones[]) carry no money, so the
 * price of each task lives here. `field` names the scan metric that measures
 * the task's % complete. Everything else is calculated from the scans.
 */
export const PAYMENT_TASKS = [
  { id: 'structure', label: 'Structure clearance', field: 'clearance_percent', price: 720_000 },
  { id: 'debris', label: 'Debris / scraping', field: 'surface_scraped_pct', price: 480_000 },
];

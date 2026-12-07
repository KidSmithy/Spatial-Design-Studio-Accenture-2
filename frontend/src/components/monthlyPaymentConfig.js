/**
 * Contract prices for the Monthly payment section, per site.
 *
 * The weekly scans (GET /api/timeline → milestones[]) carry no money, so the
 * price of each task lives here. `field` names the scan metric that measures
 * the task's % complete. Every site uses the same two metrics and the same
 * calculation (paymentModel.js); only the task names and prices differ.
 */

// Zones 2 and 3: building demolition contract (S$1,200,000).
const DEMOLITION_TASKS = [
  { id: 'structure', label: 'Structure clearance', field: 'clearance_percent', price: 720_000 },
  { id: 'debris', label: 'Debris / scraping', field: 'surface_scraped_pct', price: 480_000 },
];

export const PAYMENT_TASKS_BY_SITE = {
  spidle: DEMOLITION_TASKS, // Zone 2
  cambridge: DEMOLITION_TASKS, // Zone 3

  // Zone 1: civil earthworks. SIMULATED prices until the real contract figures are known.
  civil: [
    { id: 'clearance', label: 'Site clearance & earthworks', field: 'clearance_percent', price: 850_000 },
    { id: 'scraping', label: 'Surface scraping', field: 'surface_scraped_pct', price: 350_000 },
  ],

  // Zone 4: Huntington substructure. SIMULATED prices until the real contract figures are known.
  huntington: [
    { id: 'substructure', label: 'Substructure works', field: 'clearance_percent', price: 1_400_000 },
    { id: 'footprint', label: 'Footprint scraping', field: 'surface_scraped_pct', price: 200_000 },
  ],
};

/** Sites whose prices are placeholders; the card labels them as simulated. */
export const SIMULATED_PRICE_SITES = new Set(['civil', 'huntington']);

/** Default task list (Zones 2 and 3). */
export const PAYMENT_TASKS = DEMOLITION_TASKS;

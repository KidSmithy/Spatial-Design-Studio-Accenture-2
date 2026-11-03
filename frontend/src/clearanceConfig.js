// Rules for the Clearance tab, in one place. Every value here is MOCK until the team agrees on it.

export const CFG = {
  // Cleared: at least clearedPct on the card's camera for clearedWeeks stored weeks in a row (MOCK)
  clearedPct: 95,
  clearedWeeks: 2,
  // Slipping: the reading once reached slipPeak and has since fallen by slipDrop points or more (MOCK)
  slipPeak: 90,
  slipDrop: 8,
  // Cameras that must count in the latest week before a card can be verified (MOCK)
  minCams: 2,
  // A card whose camera works shows "Data too old" when the latest stored week is more than this many days before today (MOCK)
  staleAfterDays: 14,
  // Weeks shown in the strip on each card; the dialog shows every week (MOCK)
  stripWeeks: 12,
  // Milliseconds per week when the dialog plays through the stored weeks (MOCK)
  playStepMs: 650,

  // Waiting on backend: the data has no field for these yet, so they are not used (MOCK)
  clearedLow: 90, // low end of a cleared reading's interval: needs clearance_lo_pct
  gapMismatch: 15, // false clear risk, reported minus measured: needs reported_clearance_pct
  minConf: 0.6, // low confidence: needs confidence
  maxOcc: 0.4, // view blocked by share of hidden ground: needs occluded_fraction

  // "Cameras disagree" uses the backend's DISPUTE verdict (DISPARITY_THRESHOLD in backend/config.py), so it has no value here.
};

// Display name per camera id. A camera not listed here uses the backend's camera_label. Example: { cam1: 'Camera 1 (mast)' }
export const CAMERA_LABELS = {};

// Display name per zone id, for card titles and the dialog heading (placeholder names). Today a zone id is its
// camera's id. A zone not listed here uses its camera's name.
export const ZONE_LABELS = { cam1: 'Zone 1', cam2: 'Zone 2' };

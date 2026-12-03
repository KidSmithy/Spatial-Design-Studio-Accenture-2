// The 8 Spidle demolition stage models, served by the backend from the bucket (models/spidle/stageN.glb).
// Source: 4_spidle_hall2/stl_v1/manifest.csv. Percent is a visual estimate from one video frame.
// Dates are mapped from the video second by calibration (5.0 s = 1 Oct 2025), not stamped on the video.
export const SPIDLE_STAGES = [
  { stage: 1, videoSecond: 13, date: '2025-10-07', percent: 0 },
  { stage: 2, videoSecond: 18, date: '2025-10-11', percent: 3 },
  { stage: 3, videoSecond: 23, date: '2025-10-16', percent: 27 },
  { stage: 4, videoSecond: 26, date: '2025-10-18', percent: 38 },
  { stage: 5, videoSecond: 29, date: '2025-10-21', percent: 58 },
  { stage: 6, videoSecond: 31, date: '2025-10-22', percent: 68 },
  { stage: 7, videoSecond: 34, date: '2025-10-25', percent: 80 },
  { stage: 8, videoSecond: 39, date: '2025-10-29', percent: 93 },
].map((s) => ({ ...s, url: `/media/models/spidle/stage${s.stage}.glb` }));

// The last stage model (29 Oct, 93%) is from before the site was fully cleared, and there is no later model.
// A week dated after it whose measured demolition is 100% is shown as cleared, not as the 93% stage.
export function spidleClearedAfterLastStage(date, clearedPercent) {
  const last = SPIDLE_STAGES[SPIDLE_STAGES.length - 1];
  return Date.parse(date) > Date.parse(last.date) && Number(clearedPercent) >= 100;
}

// Milestones carry a weekly date, not a video second, so the closest stage is chosen by date.
export function nearestSpidleStage(date) {
  const target = Date.parse(date);
  if (Number.isNaN(target)) return SPIDLE_STAGES[0].stage;
  let best = SPIDLE_STAGES[0];
  for (const s of SPIDLE_STAGES) {
    if (Math.abs(Date.parse(s.date) - target) < Math.abs(Date.parse(best.date) - target)) best = s;
  }
  return best.stage;
}

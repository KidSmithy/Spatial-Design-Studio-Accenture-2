import React, { useState } from 'react';
import { ShieldCheck, AlertCircle, Calendar, Compass, Maximize2 } from 'lucide-react';
import { showTimestamp } from '../api';
import ClipPlayer from './ClipPlayer';
import CameraOfflinePlaceholder from './CameraOfflinePlaceholder';
import ImageLightboxModal from './ImageLightboxModal';

const EXCLUSION_TEXT = {
  NO_FOOTAGE: 'Camera offline',
  OCCLUDED: 'Left out: view blocked',
  SITE_NOT_IN_VIEW: 'Left out: site not in view',
};

// Camera check in plain words (the backend's verdict)
const VERDICT_TEXT = {
  CONCURRENT_AGREEMENT: 'Cameras agree',
  DISPUTE: 'Cameras disagree',
  SINGLE_SOURCE: '1 camera (nothing to cross-check)',
};

const CARD = 'bg-panel rounded-[20px] overflow-hidden flex flex-col';
const TAG = 'absolute top-3 left-3 rounded-full bg-white/90 px-3 py-1 text-xs font-bold text-ink pointer-events-none';

// Maps a stored weekly milestone into the display shape expected by CameraPanel.
function fromMilestone(m) {
  const sortedCameras = [...m.cameras].sort((a, b) => {
    const aBase = Boolean(a.is_baseline || a.camera_id?.endsWith('_baseline'));
    const bBase = Boolean(b.is_baseline || b.camera_id?.endsWith('_baseline'));
    if (aBase !== bBase) return aBase ? -1 : 1;
    return 0;
  });
  return {
    heading: `Milestone week ${m.week}`,
    date: m.date,
    verdict: m.verdict,
    reasoning: m.notes,
    mean: m.clearance_percent,
    min: m.clearance_min_pct,
    max: m.clearance_max_pct,
    spread: m.spread_pct,
    cameras: sortedCameras.map((c) => ({
      id: c.camera_id,
      label: c.camera_label,
      status: c.status,
      included: c.included,
      exclusionCode: c.exclusion_code,
      exclusionDetail: c.exclusion_detail,
      timestamp: c.timestamp,
      frameUrl: c.frame_url,
      clearance: c.clearance_pct,
      scraped: c.surface_scraped_pct,
      obstructed: c.occlusion_observed,
      evidence: c.evidence,
      baselineUrl: c.baseline_frame_url,
      weekNote: c.change_since_previous_week,
      monthNote: c.change_since_previous_month,
      dropped: !!c.progress_dropped,
      dropExplanation: c.drop_explanation,
      originalClearance: c.original_clearance_pct,
      isBaseline: Boolean(c.is_baseline || c.camera_id?.endsWith('_baseline')),
    })),
  };
}

function CameraPanel({ cam, date, onOpenLightbox, dayOneShown }) {
  const active = cam.status === 'ACTIVE';

  if (cam.isBaseline) {
    return (
      <div className={CARD}>
        <div className="px-5 pt-4 pb-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Compass className="w-4 h-4 text-accent" />
            <span className="text-sm font-bold text-ink">{cam.label}</span>
          </div>
          <span className="rounded-full bg-accent/10 px-2.5 py-1 text-xs font-bold text-accent-ink">Day 1 photo</span>
        </div>

        <div
          role="button"
          tabIndex={0}
          onClick={() =>
            onOpenLightbox &&
            onOpenLightbox({
              src: cam.frameUrl || cam.baselineUrl,
              title: `${cam.label} (Pre-Demolition State)`,
              timestamp: showTimestamp(cam.timestamp),
              note: cam.evidence || 'Day 1 pre-demolition baseline reference image.',
            })
          }
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              onOpenLightbox &&
                onOpenLightbox({
                  src: cam.frameUrl || cam.baselineUrl,
                  title: `${cam.label} (Pre-Demolition State)`,
                  timestamp: showTimestamp(cam.timestamp),
                  note: cam.evidence || 'Day 1 pre-demolition baseline reference image.',
                });
            }
          }}
          className="relative mx-4 aspect-video rounded-2xl bg-ink flex items-center justify-center overflow-hidden group cursor-pointer focus:outline-none focus:ring-2 focus:ring-accent"
        >
          <img
            src={cam.frameUrl || cam.baselineUrl}
            alt={`${cam.label} baseline`}
            className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
          />
          <div className={TAG}>Day 1, {showTimestamp(cam.timestamp).slice(0, 10)}</div>
          <div className="absolute inset-0 bg-ink/30 opacity-0 group-hover:opacity-100 transition flex items-center justify-center">
            <span className="flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-ink/80 text-white text-xs font-medium shadow-md">
              <Maximize2 className="w-3.5 h-3.5 text-lavender" /> Click to enlarge
            </span>
          </div>
        </div>

        <div className="px-5 py-4 text-sm space-y-2">
          <div className="flex justify-between items-center">
            <span className="text-muted">Starting point</span>
            <span className="font-bold">0% cleared (nothing removed yet)</span>
          </div>
          <p className="text-xs text-muted leading-relaxed">
            {cam.evidence || 'Starting condition that later weeks are measured against.'}
          </p>
          <p className="text-xs text-muted">A still photo from Day 1. Play the video on the camera next to it.</p>
        </div>
      </div>
    );
  }

  return (
    <div className={CARD}>
      <div className="px-5 pt-4 pb-3 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className={`w-2.5 h-2.5 rounded-full ${active ? 'bg-positive' : 'bg-critical'}`} title={active ? 'Camera online' : 'Camera offline'}></span>
          <span className="text-sm font-bold text-ink">{cam.label}</span>
        </div>
        {active && cam.included && (
          <span className="rounded-full bg-positive/10 px-2.5 py-1 text-xs font-bold text-positive-ink flex items-center gap-1">
            <ShieldCheck className="w-3.5 h-3.5" /> Counted
          </span>
        )}
        {(!active || !cam.included) && (
          <span className="rounded-full bg-warn/15 px-2.5 py-1 text-xs font-bold text-warn-ink flex items-center gap-1">
            <AlertCircle className="w-3.5 h-3.5" /> {EXCLUSION_TEXT[cam.exclusionCode]}
          </span>
        )}
      </div>

      <div className="relative mx-4 aspect-video rounded-2xl bg-ink flex items-center justify-center overflow-hidden">
        {active && <ClipPlayer date={date} cameraId={cam.id} poster={cam.frameUrl} label={cam.label} />}
        {!active && (
          <CameraOfflinePlaceholder
            cameraLabel={cam.label}
            date={date}
            detail={cam.exclusionDetail}
          />
        )}
        {active && (
          <div className={TAG}>{showTimestamp(cam.timestamp).slice(0, 16)} video</div>
        )}
      </div>

      {active && (
        <div className="px-5 py-4 text-sm space-y-2">
          <div className="grid grid-cols-3 gap-3">
            <div className="rounded-xl bg-canvas px-3 py-2"><p className="text-xs text-muted">Cleared since Day 1</p><p className="text-lg font-extrabold">{cam.clearance}%</p></div>
            <div className="rounded-xl bg-canvas px-3 py-2"><p className="text-xs text-muted">Surface scraped</p><p className="text-lg font-extrabold">{cam.scraped}%</p></div>
            <div className="rounded-xl bg-canvas px-3 py-2"><p className="text-xs text-muted">View blocked</p><p className={`text-lg font-extrabold ${cam.obstructed ? 'text-warn-ink' : ''}`}>{cam.obstructed ? 'Yes' : 'No'}</p></div>
          </div>
          {cam.originalClearance != null && cam.originalClearance !== cam.clearance && (
            <div className="flex justify-between text-xs">
              <span className="text-muted">Before the cameras re-checked</span>
              <span className="font-bold">{cam.originalClearance}%</span>
            </div>
          )}
          {!cam.included && cam.exclusionDetail && <p className="text-xs text-warn-ink">{cam.exclusionDetail}</p>}
          <p className="text-xs font-bold text-accent-ink pt-1">What the camera saw</p>
          <p className="text-sm leading-relaxed">{cam.evidence}</p>
          {cam.dropped && (
            <p className="text-sm text-critical">
              <span className="font-semibold">Progress dropped.</span> {cam.dropExplanation}
            </p>
          )}
          {(cam.weekNote || cam.monthNote) && (
            <div className="text-sm space-y-1 pt-1">
              {cam.weekNote && <p><span className="font-semibold">Since last week:</span> {cam.weekNote}</p>}
              {cam.monthNote && <p><span className="font-semibold">Since last month:</span> {cam.monthNote}</p>}
            </div>
          )}
          {/* Only offered when there is no Day 1 card beside the cameras already */}
          {cam.baselineUrl && !dayOneShown && (
            <details className="pt-1">
              <summary className="cursor-pointer text-xs font-semibold text-accent-ink">Show Day 1 photo</summary>
              <img src={cam.baselineUrl} alt={`${cam.label} baseline`} className="mt-1 w-full rounded border border-line" />
            </details>
          )}
        </div>
      )}
    </div>
  );
}

export default function DualViewport({
  selectedDate,
  onDateChange,
  bounds,
  milestone,
  timelineState,
}) {
  const [lightboxImage, setLightboxImage] = useState(null);

  const view = milestone ? fromMilestone(milestone) : null;

  return (
    <section aria-label="Daily inspection" className="space-y-4">
      {/* Top: pick a day, and this day's overall reading right next to it */}
      <div className="grid grid-cols-12 gap-4">
        <div className="col-span-12 lg:col-span-4 bg-panel rounded-[20px] p-[22px] flex flex-col gap-3">
          <div>
            <h2 className="text-base font-bold text-ink flex items-center gap-2">
              <Calendar className="w-5 h-5 text-accent" /> Day to inspect
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-muted">
              Each camera's video at about 12:00 on this day. The time is burned into the frame, and every camera counts equally.
            </p>
          </div>
          <label htmlFor="footage-date" className="sr-only">Date</label>
          <input
            id="footage-date"
            type="date"
            value={selectedDate}
            min={bounds ? bounds.min : undefined}
            max={bounds ? bounds.max : undefined}
            onChange={(e) => onDateChange(e.target.value)}
            className="w-fit rounded-full border-[1.5px] border-accent/40 bg-lavender/20 px-5 py-2.5 text-base font-bold text-accent-ink focus:outline-none focus:ring-2 focus:ring-accent"
          />
          {view && <p className="text-sm font-semibold text-accent-ink">{view.heading.replace('Milestone week', 'Weekly check, week')}, {view.date}</p>}
        </div>

        {view && (
          <div className="col-span-12 lg:col-span-8 bg-ink text-white rounded-[20px] p-[22px]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-lavender">This day's reading</h2>
              <span className="rounded-full bg-white/10 px-3 py-1 text-xs font-bold">Camera check: {VERDICT_TEXT[view.verdict] || view.verdict}</span>
            </div>
            <div className="mt-3 grid grid-cols-3 gap-4">
              <div><p className="text-xs text-white/75">Average across cameras</p><p className="text-[30px] font-extrabold leading-tight">{view.mean}%</p><p className="text-xs text-white/75">cleared</p></div>
              <div><p className="text-xs text-white/75">Lowest to highest</p><p className="text-[30px] font-extrabold leading-tight">{view.min}–{view.max}%</p></div>
              <div><p className="text-xs text-white/75">Difference between cameras</p><p className="text-[30px] font-extrabold leading-tight">{view.spread}%</p></div>
            </div>
            <p className="mt-3 border-t border-white/15 pt-3 text-sm leading-relaxed text-white/80">{view.reasoning}</p>
          </div>
        )}
      </div>

      {!view && (
        <div className="bg-panel rounded-[20px] p-6 text-sm text-muted">
          {timelineState.loading
            ? 'Waiting for the timeline…'
            : selectedDate
              ? `${selectedDate} is not a weekly check day. Pick a week on the Overview curve or in Insights.`
              : 'Pick a date above, or select a milestone on the Overview curve.'}
        </div>
      )}

      {view && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {[...view.cameras]
              .sort((a, b) => {
                const aBase = Boolean(a.isBaseline || a.id?.endsWith('_baseline'));
                const bBase = Boolean(b.isBaseline || b.id?.endsWith('_baseline'));
                if (aBase !== bBase) return aBase ? -1 : 1;
                return 0;
              })
              .map((cam) => (
              <CameraPanel
                key={`${view.heading}-${view.date}-${cam.id}`}
                cam={cam}
                date={view.date}
                onOpenLightbox={setLightboxImage}
                dayOneShown={view.cameras.some((c) => c.isBaseline || c.id?.endsWith('_baseline'))}
              />
            ))}
          </div>

          <ImageLightboxModal
            isOpen={Boolean(lightboxImage)}
            onClose={() => setLightboxImage(null)}
            src={lightboxImage?.src}
            title={lightboxImage?.title}
            timestamp={lightboxImage?.timestamp}
            note={lightboxImage?.note}
          />

        </>
      )}
    </section>
  );
}

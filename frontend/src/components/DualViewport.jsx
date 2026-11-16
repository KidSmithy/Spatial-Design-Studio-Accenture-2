import React, { useState } from 'react';
import { Camera, ShieldCheck, AlertCircle, Calendar, Compass, Maximize2 } from 'lucide-react';
import { showTimestamp } from '../api';
import ClipPlayer from './ClipPlayer';
import CameraOfflinePlaceholder from './CameraOfflinePlaceholder';
import ImageLightboxModal from './ImageLightboxModal';

const EXCLUSION_TEXT = {
  NO_FOOTAGE: 'CAMERA OFFLINE',
  OCCLUDED: 'EXCLUDED: VIEW OBSTRUCTED',
  SITE_NOT_IN_VIEW: 'EXCLUDED: SITE NOT IN VIEW',
};

// Both the stored milestone and a live investigation describe each camera the same way; this maps
// either into one shape so the panels do not care which one they are showing.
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

function fromInvestigation(r) {
  const sortedCameras = [...r.cameras].sort((a, b) => {
    const aBase = Boolean(a.is_baseline || a.camera_id?.endsWith('_baseline'));
    const bBase = Boolean(b.is_baseline || b.camera_id?.endsWith('_baseline'));
    if (aBase !== bBase) return aBase ? -1 : 1;
    return 0;
  });
  return {
    heading: 'Investigation',
    date: r.date,
    verdict: r.verdict,
    reasoning: r.arbiter_reasoning,
    mean: r.clearance_percent,
    min: r.clearance_min_pct,
    max: r.clearance_max_pct,
    spread: r.spread_pct,
    cameras: sortedCameras.map((c) => ({
      id: c.camera_id,
      label: c.camera_label,
      status: c.status,
      included: c.included,
      exclusionCode: c.exclusion_code,
      exclusionDetail: c.exclusion_detail,
      timestamp: c.timestamp,
      frameUrl: c.frame_url,
      clearance: c.measurement ? c.measurement.clearance_percent : null,
      scraped: c.measurement ? c.measurement.surface_scraped_percent : null,
      obstructed: c.measurement ? c.measurement.canopy_occlusion_observed : null,
      evidence: c.measurement ? c.measurement.evidence : null,
      baselineUrl: c.baseline_frame_url,
      weekNote: c.measurement ? c.measurement.change_since_previous_week : null,
      monthNote: c.measurement ? c.measurement.change_since_previous_month : null,
      dropped: c.measurement ? c.measurement.progress_dropped : false,
      dropExplanation: c.measurement ? c.measurement.drop_explanation : null,
      originalClearance: null,
      isBaseline: Boolean(c.is_baseline || c.camera_id?.endsWith('_baseline')),
    })),
  };
}

function CameraPanel({ cam, date, onOpenLightbox }) {
  const active = cam.status === 'ACTIVE';

  if (cam.isBaseline) {
    return (
      <div className="bg-panel border border-line rounded-xl overflow-hidden flex flex-col shadow-sm">
        <div className="px-4 py-2.5 bg-canvas border-b border-line flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Compass className="w-3.5 h-3.5 text-accent" />
            <span className="text-xs font-bold text-ink tracking-wide uppercase">{cam.label}</span>
          </div>
          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-accent/10 text-accent border border-accent/30 font-bold flex items-center gap-1">
            DAY 1 REFERENCE
          </span>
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
          className="relative aspect-video bg-ink flex items-center justify-center overflow-hidden group cursor-pointer border-b border-line focus:outline-none focus:ring-2 focus:ring-accent"
        >
          <img
            src={cam.frameUrl || cam.baselineUrl}
            alt={`${cam.label} baseline`}
            className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
          />
          <div className="absolute top-2 right-2 bg-ink/80 px-2.5 py-1 rounded text-[11px] font-mono text-white pointer-events-none">
            {showTimestamp(cam.timestamp).slice(0, 10)} (Day 1)
          </div>
          <div className="absolute inset-0 bg-ink/30 opacity-0 group-hover:opacity-100 transition flex items-center justify-center">
            <span className="flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-ink/80 text-white text-xs font-medium shadow-md">
              <Maximize2 className="w-3.5 h-3.5 text-accent" /> Click to enlarge baseline
            </span>
          </div>
        </div>

        <div className="p-3 bg-panel text-xs border-t border-line font-mono space-y-1.5">
          <div className="flex justify-between items-center">
            <span className="text-muted">Benchmark Condition</span>
            <span className="text-accent font-bold">0.0% cleared (Intact)</span>
          </div>
          <p className="text-[11px] text-muted font-sans leading-relaxed pt-1">
            {cam.evidence || 'Baseline pre-demolition condition used to benchmark subsequent teardown.'}
          </p>
          <p className="text-[10px] text-muted font-sans italic">
            Day 1 static benchmark image. Dynamic video playback is available on the current inspection camera.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="bg-panel border border-line rounded-xl overflow-hidden flex flex-col shadow-sm">
      <div className="px-4 py-2.5 bg-canvas border-b border-line flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className={`w-2.5 h-2.5 rounded-full ${active ? 'bg-positive' : 'bg-critical'}`}></span>
          <span className="text-xs font-bold text-ink tracking-wide uppercase">{cam.label}</span>
        </div>
        {active && cam.included && (
          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-positive/10 text-positive border border-positive/40 font-bold flex items-center gap-1">
            <ShieldCheck className="w-3 h-3" /> COUNTED
          </span>
        )}
        {(!active || !cam.included) && (
          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-critical/10 text-critical border border-critical/40 font-bold flex items-center gap-1">
            <AlertCircle className="w-3 h-3" /> {EXCLUSION_TEXT[cam.exclusionCode]}
          </span>
        )}
      </div>

      <div className="relative aspect-video bg-ink flex items-center justify-center overflow-hidden">
        {active && <ClipPlayer date={date} cameraId={cam.id} poster={cam.frameUrl} label={cam.label} />}
        {!active && (
          <CameraOfflinePlaceholder
            cameraLabel={cam.label}
            date={date}
            detail={cam.exclusionDetail}
          />
        )}
        {active && (
          <div className="absolute top-2 right-2 bg-ink/80 px-2.5 py-1 rounded text-[11px] font-mono text-white pointer-events-none">
            {showTimestamp(cam.timestamp)}
          </div>
        )}
      </div>

      {active && (
        <div className="p-3 bg-panel text-xs border-t border-line font-mono space-y-1">
          <div className="flex justify-between">
            <span className="text-muted">Progress since baseline / scraped</span>
            <span className="text-ink">{cam.clearance}% / {cam.scraped}%</span>
          </div>
          {cam.originalClearance != null && cam.originalClearance !== cam.clearance && (
            <div className="flex justify-between">
              <span className="text-muted">Before the cameras re-checked</span>
              <span className="text-ink">{cam.originalClearance}%</span>
            </div>
          )}
          <div className="flex justify-between">
            <span className="text-muted">View obstructed</span>
            <span className={cam.obstructed ? 'text-warn' : 'text-ink'}>{cam.obstructed ? 'Yes' : 'No'}</span>
          </div>
          {!cam.included && cam.exclusionDetail && (
            <p className="text-[11px] text-warn font-sans">{cam.exclusionDetail}</p>
          )}
          <p className="text-[11px] text-muted font-sans pt-1">{cam.evidence}</p>
          {cam.dropped && (
            <p className="text-[11px] text-critical font-sans">
              <span className="font-semibold">Progress dropped.</span> {cam.dropExplanation}
            </p>
          )}
          {(cam.weekNote || cam.monthNote) && (
            <div className="text-[11px] text-muted font-sans space-y-0.5 pt-1">
              {cam.weekNote && <p><span className="font-semibold text-ink">Since last week:</span> {cam.weekNote}</p>}
              {cam.monthNote && <p><span className="font-semibold text-ink">Since last month:</span> {cam.monthNote}</p>}
            </div>
          )}
          {cam.baselineUrl && (
            <details className="pt-1 font-sans">
              <summary className="cursor-pointer text-[11px] text-accent">Show baseline image</summary>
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
  investigation,
  timelineState,
}) {
  const [lightboxImage, setLightboxImage] = useState(null);

  const view =
    investigation && investigation.date === selectedDate
      ? fromInvestigation(investigation)
      : milestone
        ? fromMilestone(milestone)
        : null;

  return (
    <section aria-label="Site Change Analysis" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-ink flex items-center gap-2">
            <Camera className="w-4 h-4 text-accent" />
            Site Change Analysis
          </h2>
          <p className="text-xs text-muted">
            Each camera's footage at about 12:00 on the selected date, with the timestamp burned into the frame. Weekly
            milestones load automatically; for any other day, ask a question in the Inspection query below. All cameras carry equal weight.
          </p>
        </div>
        {view && (
          <div className="flex items-center gap-2 text-xs font-mono">
            <span className="text-muted">{view.heading}:</span>
            <span className="px-2.5 py-1 rounded-md bg-canvas text-accent border border-line font-bold">{view.date}</span>
          </div>
        )}
      </div>

      <div className="bg-panel border border-line rounded-xl p-4">
        <div className="flex flex-col gap-1 w-fit">
          <label htmlFor="footage-date" className="text-xs font-medium text-ink flex items-center gap-1">
            <Calendar className="w-3.5 h-3.5 text-accent" /> Date (YYYY-MM-DD)
          </label>
          <input
            id="footage-date"
            type="date"
            value={selectedDate}
            min={bounds ? bounds.min : undefined}
            max={bounds ? bounds.max : undefined}
            onChange={(e) => onDateChange(e.target.value)}
            className="bg-canvas border border-line rounded-lg px-3 py-2 text-sm text-ink focus:outline-none focus:border-accent font-mono shadow-inner"
          />
        </div>
      </div>

      {!view && (
        <div className="bg-panel border border-line rounded-xl p-6 text-sm text-muted">
          {timelineState.loading
            ? 'Waiting for the timeline…'
            : selectedDate
              ? `${selectedDate} is not a weekly milestone. Ask a question in the Inspection query below to analyse it.`
              : 'Pick a date above, or select a milestone on the Overview curve.'}
        </div>
      )}

      {view && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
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

          <div className="bg-panel border border-line rounded-lg p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs font-mono">
            <div className="max-w-3xl">
              <div className="flex items-center gap-2">
                <span className="font-bold text-ink uppercase tracking-wider">Arbiter:</span>
                <span className="px-2 py-0.5 rounded bg-accent/10 text-accent border border-accent/40 font-bold">{view.verdict}</span>
              </div>
              <p className="text-[11px] text-muted mt-1 font-sans">{view.reasoning}</p>
            </div>
            <div className="flex items-center gap-4">
              <div className="text-right">
                <span className="text-[10px] text-muted block">MEAN</span>
                <span className="text-accent font-bold">{view.mean}%</span>
              </div>
              <div className="text-right">
                <span className="text-[10px] text-muted block">RANGE</span>
                <span className="text-ink font-bold">{view.min}–{view.max}%</span>
              </div>
              <div className="text-right">
                <span className="text-[10px] text-muted block">SPREAD</span>
                <span className="text-ink font-bold">{view.spread}%</span>
              </div>
            </div>
          </div>
        </>
      )}
    </section>
  );
}

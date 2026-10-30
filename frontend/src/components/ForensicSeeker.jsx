import React, { useState } from 'react';
import { Search, Play, RotateCcw, Truck, HardHat, Activity, TreePine } from 'lucide-react';
import ErrorBox from './ErrorBox';
import { showTimestamp } from '../api';

const yesNo = (v) => (v ? 'Yes' : 'No');

function CameraFindings({ cam }) {
  const a = cam.machinery_analysis;
  const m = cam.measurement;
  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
      <div className="lg:col-span-7 bg-ink rounded-xl overflow-hidden border border-line flex flex-col shadow-md">
        <div className="bg-canvas px-3.5 py-2 flex items-center justify-between text-xs font-mono text-ink border-b border-line">
          <span className="flex items-center gap-1.5">
            <Play className="w-3.5 h-3.5 text-accent" />
            {cam.camera_label} clip centred on {showTimestamp(cam.timestamp)}
          </span>
          <span className="px-2 py-0.5 rounded bg-accent/10 text-accent border border-accent/40 text-[10px] font-bold">
            {cam.resolution} • {cam.duration_seconds}s
          </span>
        </div>
        <div className="relative aspect-video bg-ink">
          <video key={cam.video_url} controls loop autoPlay muted playsInline className="w-full h-full object-contain" src={cam.video_url}>
            Your browser does not support the video tag.
          </video>
        </div>
      </div>

      <div className="lg:col-span-5 bg-canvas border border-line rounded-xl p-4 space-y-3 shadow-md">
        <span className="text-xs font-bold text-ink uppercase tracking-wider flex items-center gap-1.5 border-b border-line pb-2">
          <Activity className="w-4 h-4 text-concrete" /> ADK vision findings
        </span>

        <p className="text-xs text-ink leading-relaxed bg-canvas p-3 rounded-lg border border-line">
          {a.gemini_summary}
        </p>

        <div>
          <span className="text-[11px] font-semibold text-muted uppercase tracking-wider block mb-1">Active machinery</span>
          {a.active_machinery.length === 0 ? (
            <p className="text-xs text-muted font-mono">None visible</p>
          ) : (
            a.active_machinery.map((name) => (
              <div key={name} className="flex items-center gap-1.5 text-xs bg-panel px-3 py-1.5 rounded border border-line font-mono text-ink mb-1">
                <Truck className="w-3.5 h-3.5 text-accent" /> {name}
              </div>
            ))
          )}
          <span className="text-[11px] font-semibold text-muted uppercase tracking-wider block mt-2 mb-1">Idle equipment</span>
          <p className="text-xs text-ink font-mono">{a.idle_equipment.length === 0 ? 'None visible' : a.idle_equipment.join(', ')}</p>
        </div>

        <div className="grid grid-cols-2 gap-2 text-xs font-mono">
          <div className="bg-canvas p-2 rounded border border-line">
            <span className="text-[10px] text-muted block">MOTION STATE</span>
            <span className="text-ink text-[11px] block">{a.motion_state}</span>
          </div>
          <div className="bg-canvas p-2 rounded border border-line">
            <span className="text-[10px] text-muted block">PEOPLE VISIBLE</span>
            <span className="text-accent font-bold flex items-center gap-1 text-[11px]">
              <HardHat className="w-3 h-3 text-warn" /> {a.worker_count}
            </span>
          </div>
        </div>

        <div className="space-y-1.5 text-[11px] font-mono">
          <div className="flex justify-between gap-3 bg-canvas px-2.5 py-1.5 rounded">
            <span className="text-muted flex items-center gap-1"><TreePine className="w-3.5 h-3.5 text-positive" /> Tree protection</span>
            <span className="text-positive text-right">{a.tree_boxing_status}</span>
          </div>
          <div className="flex justify-between bg-canvas px-2.5 py-1.5 rounded">
            <span className="text-muted">Silt fence intact</span><span className="text-ink">{yesNo(a.safety_silt_fence_intact)}</span>
          </div>
          <div className="flex justify-between bg-canvas px-2.5 py-1.5 rounded">
            <span className="text-muted">Soil hauling</span><span className="text-ink">{yesNo(a.soil_hauling_detected)}</span>
          </div>
          <div className="flex justify-between bg-canvas px-2.5 py-1.5 rounded">
            <span className="text-muted">Ground scraping (analyst)</span><span className="text-accent">{a.ground_scraping_percent}%</span>
          </div>
        </div>

        <div className="pt-2 border-t border-line text-[11px] font-mono text-muted space-y-0.5">
          <div>Measured clearance {m.clearance_percent}% • scraped {m.surface_scraped_percent}% • boxed trees visible {m.boxed_trees_visible}</div>
          <div>View obstructed: {yesNo(m.canopy_occlusion_observed)}</div>
        </div>
      </div>
    </div>
  );
}

export default function ForensicSeeker({ selectedDate, state }) {
  const [tab, setTab] = useState(null);
  const result = state.data;
  const activeCams = result ? result.cameras.filter((c) => c.status === 'ACTIVE') : [];
  const shown = activeCams.find((c) => c.camera_id === tab) || activeCams[0];

  return (
    <section id="forensic-seeker" aria-label="On-Demand Forensic Daily Seeker" className="bg-panel border border-line rounded-xl p-5 space-y-4 shadow-sm scroll-mt-24">
      <div className="border-b border-line pb-4">
        <h2 className="text-base font-semibold text-ink flex items-center gap-2">
          <Search className="w-4 h-4 text-accent" />
          On-Demand Forensic Daily Seeker
        </h2>
        <p className="text-xs text-muted">
          Results of pressing Investigate above. Each camera's footage is searched for the frame nearest the reference time, a clip is cut around it,
          and ADK vision agents analyse it. A date that has not been analysed before takes a minute or more.
        </p>
      </div>

      {state.loading && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted font-mono">
          <RotateCcw className="w-4 h-4 animate-spin text-accent" />
          Analysing {selectedDate}… this can take a minute or more.
        </p>
      )}

      {state.error && <ErrorBox title={`Investigation failed${selectedDate ? ` for ${selectedDate}` : ''}`} error={state.error} />}

      {!state.loading && !state.error && !result && (
        <p className="text-sm text-muted">No investigation run yet. Choose a date in Daily Footage above and press Investigate.</p>
      )}

      {result && (
        <div className="space-y-4">
          <div className="bg-canvas border border-line rounded-lg p-3 text-xs font-mono flex flex-wrap items-center justify-between gap-3">
            <div className="max-w-3xl">
              <span className="font-bold text-ink">{result.date}</span>
              <span className="ml-2 px-2 py-0.5 rounded bg-accent/10 text-accent border border-accent/40 font-bold">{result.verdict}</span>
              <p className="text-[11px] text-muted mt-1 font-sans">{result.arbiter_reasoning}</p>
            </div>
            <div className="text-right text-ink">
              Mean <span className="text-accent font-bold">{result.clearance_percent}%</span> • range {result.clearance_min_pct}–{result.clearance_max_pct}% • spread {result.spread_pct}%
            </div>
          </div>

          {result.cameras.filter((c) => c.status !== 'ACTIVE').map((c) => (
            <p key={c.camera_id} className="text-xs text-warn font-mono">{c.camera_label}: no footage. {c.exclusion_detail}</p>
          ))}

          <div className="flex gap-2">
            {activeCams.map((c) => (
              <button
                key={c.camera_id}
                type="button"
                onClick={() => setTab(c.camera_id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-mono border transition ${
                  shown && shown.camera_id === c.camera_id
                    ? 'bg-accent/10 text-accent border-accent/40'
                    : 'bg-canvas text-ink border-line hover:bg-line'
                }`}
              >
                {c.camera_label}
                {!c.included && ' (excluded)'}
              </button>
            ))}
          </div>

          {shown && <CameraFindings cam={shown} />}
        </div>
      )}
    </section>
  );
}

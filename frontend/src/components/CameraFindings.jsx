import React from 'react';
import { Play, Truck, HardHat, Activity, TreePine } from 'lucide-react';
import { showTimestamp } from '../api';

const yesNo = (v) => (v ? 'Yes' : 'No');

// One camera's result from /api/investigate: the clip on the left, the ADK vision findings on the right
export default function CameraFindings({ cam }) {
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
          <video key={cam.video_url} controls autoPlay muted playsInline className="w-full h-full object-contain" src={cam.video_url}>
            Your browser does not support the video tag.
          </video>
        </div>
      </div>

      <div className="lg:col-span-5 bg-canvas border border-line rounded-xl p-4 space-y-3 shadow-md">
        <div className="flex items-center justify-between border-b border-line pb-2">
          <span className="text-xs font-bold text-ink uppercase tracking-wider flex items-center gap-1.5">
            <Activity className="w-4 h-4 text-concrete" /> ADK Video Motion Findings
          </span>
          <span className="px-2 py-0.5 rounded bg-positive/10 text-positive border border-positive/30 text-[10px] font-mono font-bold">
            Video Native
          </span>
        </div>

        <p className="text-xs text-ink leading-relaxed bg-canvas p-3 rounded-lg border border-line">
          {a.gemini_summary}
        </p>

        <div>
          <span className="text-[11px] font-semibold text-muted uppercase tracking-wider block mb-1">Active machinery (in motion)</span>
          {a.active_machinery.length === 0 ? (
            <p className="text-xs text-muted font-mono">None visible</p>
          ) : (
            a.active_machinery.map((name) => (
              <div key={name} className="flex items-center gap-1.5 text-xs bg-panel px-3 py-1.5 rounded border border-line font-mono text-ink mb-1">
                <Truck className="w-3.5 h-3.5 text-accent animate-pulse" /> {name}
              </div>
            ))
          )}
          <span className="text-[11px] font-semibold text-muted uppercase tracking-wider block mt-2 mb-1">Idle equipment</span>
          <p className="text-xs text-ink font-mono">{a.idle_equipment.length === 0 ? 'None visible' : a.idle_equipment.join(', ')}</p>
        </div>

        {a.hauling_movements && a.hauling_movements.length > 0 && (
          <div>
            <span className="text-[11px] font-semibold text-muted uppercase tracking-wider block mb-1">Hauling transit movements</span>
            <div className="space-y-1">
              {a.hauling_movements.map((move, idx) => (
                <div key={idx} className="text-[11px] font-mono text-accent bg-accent/5 border border-accent/20 px-2 py-1 rounded">
                  • {move}
                </div>
              ))}
            </div>
          </div>
        )}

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

        {a.worker_operations && a.worker_operations.length > 0 && (
          <div className="bg-canvas p-2.5 rounded border border-line">
            <span className="text-[10px] text-muted block uppercase tracking-wider mb-1">Observed worker operations</span>
            <div className="flex flex-wrap gap-1.5">
              {a.worker_operations.map((op, idx) => (
                <span key={idx} className="px-2 py-0.5 rounded bg-warn/10 text-warn border border-warn/30 text-[10px] font-mono font-medium">
                  {op}
                </span>
              ))}
            </div>
          </div>
        )}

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

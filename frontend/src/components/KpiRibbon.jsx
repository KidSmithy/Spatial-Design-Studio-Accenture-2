import React from 'react';
import { TrendingUp, TreePine, Video, ShieldCheck } from 'lucide-react';
import ErrorBox from './ErrorBox';

const card = 'bg-panel border border-line rounded-xl p-4 shadow-sm relative overflow-hidden flex flex-col justify-between';
const label = 'text-xs font-medium text-muted uppercase tracking-wider';

export default function KpiRibbon({ state }) {
  if (state.loading) {
    return (
      <section aria-label="Executive KPI Ribbon" className="bg-panel border border-line rounded-xl p-4 text-sm text-muted font-mono">
        Loading site KPIs…
      </section>
    );
  }
  if (state.error) {
    return (
      <section aria-label="Executive KPI Ribbon">
        <ErrorBox title="Site KPIs unavailable" error={state.error} />
      </section>
    );
  }

  const k = state.data;

  return (
    <section aria-label="Executive KPI Ribbon" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <div className={card}>
        <div>
          <div className="flex items-center justify-between">
            <span className={label}>Progress Since Start</span>
            <TrendingUp className="w-4 h-4 text-accent" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-ink tracking-tight">{k.overall_clearance_percent}%</span>
            <span className="text-xs text-muted font-mono">scraped {k.surface_scraping_pct}%</span>
          </div>
        </div>
        <div className="mt-3">
          <div className="w-full bg-line rounded-full h-2 overflow-hidden">
            <div
              className="bg-accent h-2 rounded-full transition-all duration-500"
              style={{ width: `${Math.min(100, k.overall_clearance_percent)}%` }}
            ></div>
          </div>
          <p className="mt-1 text-[10px] text-muted font-mono">
            Equal-weight camera mean at the latest milestone ({k.latest_milestone_date}, week {k.weeks_measured})
          </p>
        </div>
      </div>

      <div className={card}>
        <div>
          <div className="flex items-center justify-between">
            <span className={label}>Boxed Trees Seen</span>
            <TreePine className="w-4 h-4 text-positive" />
          </div>
          <div className="mt-2">
            <span className="text-3xl font-extrabold text-ink tracking-tight">{k.total_trees_boxed}</span>
          </div>
        </div>
        <p className="mt-3 text-[11px] text-muted">
          Highest count visible in any single measured frame. A lower bound on the site total.
        </p>
      </div>

      <div className={card}>
        <div>
          <div className="flex items-center justify-between">
            <span className={label}>Camera Coverage</span>
            <Video className="w-4 h-4 text-warn" />
          </div>
          <div className="mt-2 space-y-1.5">
            {k.cameras.map((c) => (
              <div key={c.camera_id} className="text-xs font-mono">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-ink">{c.camera_label}</span>
                  <span className={c.milestones_without_footage.length ? 'text-warn' : 'text-positive'}>
                    {c.milestones_with_footage}/{k.weeks_measured} milestones
                  </span>
                </div>
                <div className="text-[10px] text-muted">
                  {c.first_timestamp.slice(0, 10)} → {c.last_timestamp.slice(0, 10)}
                </div>
              </div>
            ))}
          </div>
        </div>
        <p className="mt-3 text-[11px] text-muted">
          Read from each video's own timestamps. Project span {k.total_project_days} days.
        </p>
      </div>

      <div className={card}>
        <div>
          <div className="flex items-center justify-between">
            <span className={label}>Camera Agreement</span>
            <ShieldCheck className="w-4 h-4 text-accent" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            {k.perspective_agreement_percent === null ? (
              <span className="text-2xl font-bold text-ink">n/a</span>
            ) : (
              <span className="text-3xl font-extrabold text-ink tracking-tight">{k.perspective_agreement_percent}%</span>
            )}
          </div>
        </div>
        <p className="mt-3 text-[11px] text-muted">
          {k.perspective_agreement_percent === null
            ? 'No milestone had two usable cameras.'
            : 'Milestones with two or more usable cameras whose readings agree within the dispute threshold.'}
        </p>
      </div>
    </section>
  );
}

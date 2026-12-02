import React from 'react';
import { TrendingUp, TreePine, Video, ShieldCheck, Layers } from 'lucide-react';
import ErrorBox from './ErrorBox';
import { HUNTINGTON_STRATA_METRICS } from './SoilStrataViewer';

const card = 'bg-panel border border-line rounded-xl p-4 shadow-sm relative overflow-hidden flex flex-col justify-between';
const label = 'text-xs font-medium text-muted uppercase tracking-wider';

export default function KpiRibbon({ state, zone = 'civil' }) {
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
  const isHuntington = zone === 'huntington';
  const latestStrata = HUNTINGTON_STRATA_METRICS[k.weeks_measured] || HUNTINGTON_STRATA_METRICS[11];
  const firstStrata = HUNTINGTON_STRATA_METRICS[1];
  const slabDelta = Number((latestStrata.slab - firstStrata.slab).toFixed(1));

  return (
    <section aria-label="Executive KPI Ribbon" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <div className={card}>
        <div>
          <div className="flex items-center justify-between">
            <span className={label}>{isHuntington ? 'Substructure Progress' : 'Progress Since Start'}</span>
            <TrendingUp className="w-4 h-4 text-accent" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-ink tracking-tight">{k.overall_clearance_percent}%</span>
            <span className="text-xs text-muted font-mono">
              {isHuntington ? `footprint ${latestStrata.footprint.toFixed(1)}%` : `scraped ${k.surface_scraping_pct}%`}
            </span>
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
            {isHuntington
              ? `Multi-Color LAB/HSV ground truth (${k.latest_milestone_date}, M${k.weeks_measured})`
              : `Equal-weight camera mean at the latest milestone (${k.latest_milestone_date}, week ${k.weeks_measured})`}
          </p>
        </div>
      </div>

      {isHuntington ? (
        <div className={card}>
          <div>
            <div className="flex items-center justify-between">
              <span className={label}>Cured Concrete Slab</span>
              <Layers className="w-4 h-4 text-positive" />
            </div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-3xl font-extrabold text-ink tracking-tight">{latestStrata.slab.toFixed(1)}%</span>
              <span className="text-xs text-positive font-mono">+{slabDelta} pts</span>
            </div>
          </div>
          <p className="mt-3 text-[11px] text-muted">
            Foundation slab & blinding coverage across the 6-point physical site fence ({firstStrata.slab}% → {latestStrata.slab}%).
          </p>
        </div>
      ) : (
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
      )}

      <div className={card}>
        <div>
          <div className="flex items-center justify-between">
            <span className={label}>{isHuntington ? 'Camera & Optical Engine' : 'Camera Coverage'}</span>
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
          {isHuntington
            ? `Project span ${k.total_project_days} days · 12-day reporting cycles · Zero fallbacks.`
            : `Read from each video's own timestamps. Project span ${k.total_project_days} days.`}
        </p>
      </div>

      {isHuntington ? (
        <div className={card}>
          <div>
            <div className="flex items-center justify-between">
              <span className={label}>Latest Ground Strata Mix</span>
              <ShieldCheck className="w-4 h-4 text-accent" />
            </div>
            <div className="mt-2.5 w-full h-3 rounded-full overflow-hidden flex border border-line">
              <div style={{ width: `${latestStrata.slab}%` }} className="bg-[#2980B9]" title={`Concrete Slab ${latestStrata.slab}%`} />
              <div style={{ width: `${latestStrata.yellowSand}%` }} className="bg-[#F4D03F]" title={`Yellow Sand ${latestStrata.yellowSand}%`} />
              <div style={{ width: `${latestStrata.terracottaClay}%` }} className="bg-[#D35400]" title={`Cut Clay ${latestStrata.terracottaClay}%`} />
              <div style={{ width: `${latestStrata.darkEarth}%` }} className="bg-[#5D4037]" title={`Dark Earth ${latestStrata.darkEarth}%`} />
            </div>
            <div className="mt-2 grid grid-cols-2 gap-x-2 gap-y-1 text-[11px] font-mono text-ink">
              <span>Slab: {latestStrata.slab}%</span>
              <span>Sand: {latestStrata.yellowSand}%</span>
              <span>Clay: {latestStrata.terracottaClay}%</span>
              <span>Dark: {latestStrata.darkEarth}%</span>
            </div>
          </div>
          <p className="mt-2 text-[11px] text-muted">
            Final milestone M{k.weeks_measured} optical pixel classification across site fence.
          </p>
        </div>
      ) : (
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
      )}
    </section>
  );
}

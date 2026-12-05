import React from 'react';
import InfoTip from './InfoTip';
import { FOCUS } from './ZoneCard';
import { HUNTINGTON_STRATA_METRICS } from './SoilStrataViewer';

// Zone 4 (Huntington) Overview: the soil layers seen each week, plus the latest ground mix.
// Same data as the old "Soil Strata Progression Matrix" and the "Latest Ground Strata Mix" card; clicking a week opens it in Insights.

const LAYERS = [
  { key: 'slab', label: 'Concrete slab', colour: '#2980B9' },
  { key: 'yellowSand', label: 'Yellow sand', colour: '#F4D03F' },
  { key: 'terracottaClay', label: 'Cut clay', colour: '#D35400' },
  { key: 'darkEarth', label: 'Dark earth', colour: '#5D4037' },
];

const DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const shortDate = (iso) => DATE.format(new Date(`${iso}T00:00:00Z`));

function LayerBar({ row, tall = false }) {
  return (
    <div className={`w-full ${tall ? 'h-4' : 'h-3'} rounded-full overflow-hidden flex bg-line`}>
      {LAYERS.map((l) => (
        <div key={l.key} style={{ width: `${row[l.key]}%`, background: l.colour }} title={`${l.label} ${row[l.key]}%`} />
      ))}
    </div>
  );
}

export default function SoilLayersCard({ milestones, latestWeek, onOpenWeek }) {
  const latest = HUNTINGTON_STRATA_METRICS[latestWeek] || HUNTINGTON_STRATA_METRICS[11];
  const rows = milestones.filter((m) => HUNTINGTON_STRATA_METRICS[m.week]);

  return (
    <section aria-label="Soil layers by week" className="bg-panel rounded-[20px] p-[22px] space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[13px] font-semibold text-muted">Soil layers by week</h2>
          <p className="mt-1 text-xs text-muted">Share of the site in each colour, from the camera's colour classification. Click a week to open it in Insights.</p>
        </div>
        <InfoTip text="Each colour is the share of the site fence area classified as that layer in the week's footage (concrete slab, yellow sand, cut clay, dark earth)." />
      </div>

      {/* Latest ground mix */}
      {latest && (
        <div className="rounded-2xl bg-canvas p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-semibold text-muted">Latest ground mix · Week {latestWeek}</p>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              {LAYERS.map((l) => (
                <span key={l.key} className="flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-sm" style={{ background: l.colour }} />
                  {l.label} <b>{latest[l.key]}%</b>
                </span>
              ))}
            </div>
          </div>
          <div className="mt-3">
            <LayerBar row={latest} tall />
          </div>
        </div>
      )}

      {/* One row per week */}
      <div className="space-y-1.5">
        {rows.map((m) => {
          const row = HUNTINGTON_STRATA_METRICS[m.week];
          return (
            <button
              key={m.week}
              type="button"
              onClick={() => onOpenWeek(m.date)}
              className={`w-full text-left grid grid-cols-12 items-center gap-4 rounded-xl px-3 py-2 hover:bg-canvas transition ${FOCUS}`}
            >
              <span className="col-span-12 md:col-span-4 flex items-center gap-2 text-sm min-w-0">
                <b>Week {m.week}</b>
                <span className="text-muted">{shortDate(m.date)}</span>
                <span className="text-muted truncate">· {row.phase}</span>
              </span>
              <span className="col-span-9 md:col-span-6">
                <LayerBar row={row} />
              </span>
              <span className="col-span-3 md:col-span-2 text-right text-sm">
                <span className="text-muted">{row.slab.toFixed(1)}% slab · </span>
                <b>{row.progress.toFixed(0)}%</b>
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

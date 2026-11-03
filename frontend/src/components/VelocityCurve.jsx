import React, { useState } from 'react';
import { TrendingUp, Calendar } from 'lucide-react';
import ErrorBox from './ErrorBox';

const PALETTE = ['#1F1E1B', '#9E9B93', '#A67C52', '#5E6B73', '#78756E'];
const W = 1000;
const H = 220;
const PX = 40;
const PY = 25;

export default function VelocityCurve({ state, selectedDate, onSelectDate }) {
  const [hovered, setHovered] = useState(null);

  if (state.loading) {
    return (
      <section aria-label="Clearance Velocity Curve" className="bg-panel border border-line rounded-xl p-5 text-sm text-muted font-mono">
        Loading timeline…
      </section>
    );
  }
  if (state.error) {
    return (
      <section aria-label="Clearance Velocity Curve">
        <ErrorBox title="Timeline unavailable" error={state.error} />
      </section>
    );
  }

  const { milestones, start_date, end_date, total_weeks } = state.data;
  const cams = milestones[0].cameras.map((c, i) => ({
    id: c.camera_id,
    label: c.camera_label,
    color: PALETTE[i % PALETTE.length],
  }));

  const plotW = W - PX * 2;
  const plotH = H - PY * 2;
  const step = plotW / Math.max(1, milestones.length - 1);
  const xAt = (i) => PX + i * step;
  const yAt = (v) => H - PY - (v / 100) * plotH;

  const line = milestones.map((m, i) => `${i === 0 ? 'M' : 'L'} ${xAt(i)} ${yAt(m.clearance_percent)}`).join(' ');
  const area = `${line} L ${xAt(milestones.length - 1)} ${H - PY} L ${xAt(0)} ${H - PY} Z`;

  // Runs of milestones where a camera had no footage, found from the data
  const bands = [];
  cams.forEach((cam, ci) => {
    let from = null;
    milestones.forEach((m, i) => {
      const off = m.cameras[ci].status !== 'ACTIVE';
      if (off && from === null) from = i;
      if (from !== null && (!off || i === milestones.length - 1)) {
        bands.push({ cam, ci, from, to: off ? i : i - 1 });
        from = null;
      }
    });
  });

  const current = milestones.find((m) => m.date === selectedDate) || hovered;
  const mid = milestones[Math.floor(milestones.length / 2)];
  const first = milestones[0];
  const last = milestones[milestones.length - 1];

  return (
    <section aria-label="Clearance Velocity Curve" className="bg-panel border border-line rounded-xl p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between mb-4 gap-2">
        <div>
          <h2 className="text-base font-semibold text-ink flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-accent" />
            Site Progress Curve, since each camera's baseline ({start_date} – {end_date})
          </h2>
          <p className="text-xs text-muted">
            {total_weeks} weekly milestones. The line is the equal-weight mean of the cameras that counted; dots are each camera's own reading.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs font-mono">
          <span className="flex items-center gap-1.5 text-accent">
            <span className="w-3 h-0.5 bg-accent inline-block"></span> Mean
          </span>
          {cams.map((c) => (
            <span key={c.id} className="flex items-center gap-1.5 text-ink">
              <span className="w-2 h-2 rounded-full inline-block" style={{ background: c.color }}></span> {c.label}
            </span>
          ))}
          <span className="flex items-center gap-1.5 text-muted">
            <span className="w-2 h-2 rounded-full inline-block border border-line"></span> excluded reading
          </span>
        </div>
      </div>

      <div className="relative w-full h-52 bg-canvas rounded-lg p-2 border border-line select-none">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-full overflow-visible" preserveAspectRatio="none">
          <defs>
            <linearGradient id="curveGradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#C85A32" stopOpacity="0.35" />
              <stop offset="100%" stopColor="#C85A32" stopOpacity="0.0" />
            </linearGradient>
          </defs>

          {[0, 25, 50, 75, 100].map((pct) => (
            <g key={pct}>
              <line x1={PX} y1={yAt(pct)} x2={W - PX} y2={yAt(pct)} stroke="#E2E0D8" strokeWidth="0.75" strokeDasharray="4 4" strokeOpacity="0.6" />
              <text x={PX - 8} y={yAt(pct) + 3} fill="#78756E" fontSize="9" fontFamily="monospace" textAnchor="end">{pct}%</text>
            </g>
          ))}

          {bands.map((b) => {
            const x0 = Math.max(PX, xAt(b.from) - step / 2);
            const x1 = Math.min(W - PX, xAt(b.to) + step / 2);
            return (
              <g key={`${b.cam.id}-${b.from}`}>
                <rect x={x0} y={PY} width={x1 - x0} height={plotH} fill={b.cam.color} fillOpacity="0.08" stroke={b.cam.color} strokeOpacity="0.35" strokeWidth="1" />
                <text x={(x0 + x1) / 2} y={PY + 12 + b.ci * 11} fill={b.cam.color} fontSize="9" fontFamily="monospace" textAnchor="middle">
                  {b.cam.label}: camera offline
                </text>
              </g>
            );
          })}

          <path d={area} fill="url(#curveGradient)" />
          <path d={line} fill="none" stroke="#C85A32" strokeWidth="2.5" strokeLinejoin="round" />

          {milestones.map((m, i) => (
            <g key={m.date}>
              {m.cameras.map((c, ci) =>
                c.status === 'ACTIVE' ? (
                  <circle
                    key={c.camera_id}
                    cx={xAt(i)}
                    cy={yAt(c.clearance_pct)}
                    r="2.6"
                    fill={c.included ? cams[ci].color : 'transparent'}
                    stroke={cams[ci].color}
                    strokeWidth="1.2"
                  />
                ) : null,
              )}
              <g
                className="cursor-pointer"
                onClick={() => onSelectDate(m.date)}
                onMouseEnter={() => setHovered(m)}
                onMouseLeave={() => setHovered(null)}
              >
                <rect x={xAt(i) - step / 2} y={PY} width={step} height={plotH} fill="transparent" />
                {selectedDate === m.date && (
                  <circle cx={xAt(i)} cy={yAt(m.clearance_percent)} r="6" fill="#C85A32" stroke="#ffffff" strokeWidth="2" />
                )}
              </g>
            </g>
          ))}
        </svg>

        {current && (
          <div className="absolute top-2 right-2 bg-panel border border-line rounded-lg p-2 text-xs font-mono shadow-xl backdrop-blur max-w-xs pointer-events-none">
            <div className="flex items-center gap-1 font-bold text-ink border-b border-line pb-1 mb-1">
              <Calendar className="w-3 h-3 text-accent" /> Week {current.week} ({current.date})
            </div>
            <div className="text-[11px] text-ink">
              Mean: <span className="font-bold text-accent">{current.clearance_percent}%</span>
              {current.spread_pct > 0 && <span className="text-muted"> (range {current.clearance_min_pct}–{current.clearance_max_pct}%)</span>}
            </div>
            <div className="text-[10px] text-muted mt-0.5">{current.verdict}</div>
            {current.cameras.map((c) => (
              <div key={c.camera_id} className="text-[10px] text-muted">
                {c.camera_label}:{' '}
                {c.status === 'ACTIVE'
                  ? `${c.clearance_pct}%${c.included ? '' : ' (excluded)'}`
                  : 'camera offline'}
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="flex justify-between text-[11px] text-muted font-mono mt-2.5 px-2">
        <span>W{first.week} {first.date}</span>
        <span>W{mid.week} {mid.date}</span>
        <span>W{last.week} {last.date}</span>
      </div>
    </section>
  );
}

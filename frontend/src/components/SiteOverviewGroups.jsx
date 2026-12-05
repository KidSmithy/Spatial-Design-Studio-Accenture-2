import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Camera, ChevronRight } from 'lucide-react';
import ErrorBox from './ErrorBox';
import ZoneEvidenceDialog from './ZoneEvidenceDialog';
import Info from './InfoTip';
import { FOCUS, clearedFigure, latestFrame } from './ZoneCard';
import { evaluate, headline, needsRto, toZones } from '../clearanceModel.js';

// The all-sites Site Overview (redesign). One headline, filters, then the zones grouped by what the RTO should do:
// Check first, Still clearing, Verified. It uses the same model as ClearancePage (toZones / evaluate / needsRto)
// and the same evidence dialog, so every status and number is worked out exactly as before.

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'need', label: 'Need an RTO', test: needsRto, tone: 'warn', highlight: true },
  { id: 'unsure', label: 'Unsure', status: 'unsure', tone: 'warn' },
  { id: 'slipping', label: 'Slipping', status: 'slipping', tone: 'warn' },
  { id: 'clearing', label: 'Clearing', status: 'clearing', tone: 'accent' },
  { id: 'verified', label: 'Verified', status: 'verified', tone: 'positive' },
];
const matches = (f, v) => f.id === 'all' || (f.test ? f.test(v) : v.status === f.status);
const DOT = { warn: 'bg-warn', accent: 'bg-accent', positive: 'bg-positive' };

const GROUPS = [
  { id: 'check', title: 'Check first', sub: 'not safe to report', dot: 'bg-warn', count: 'text-warn-ink', test: needsRto },
  { id: 'clearing', title: 'Still clearing', sub: 'work in progress', dot: 'bg-accent', count: 'text-accent', test: (v) => v.status === 'clearing' },
  { id: 'verified', title: 'Verified', sub: 'held cleared 2+ weeks', dot: 'bg-positive', count: 'text-positive-ink', test: (v) => v.status === 'verified' },
];

const CHIP = {
  verified: 'bg-positive/10 text-positive-ink',
  clearing: 'bg-accent/10 text-accent-ink',
  slipping: 'bg-warn/15 text-warn-ink',
  mismatch: 'bg-critical/10 text-critical',
  unsure: 'bg-warn/15 text-warn-ink',
};

const daysText = (n) => (n === 1 ? '1 day' : `${n} days`);
// "36 days ago", or the stored date itself when it is in the future (the data should never be newer than today)
const ageText = (v) => (v.ageDays >= 0 ? `${daysText(v.ageDays)} ago` : v.latest.date);

// Name shown for a card: "Zone 1 · Camera 2" when a zone has several cameras, otherwise just "Zone 2"
const nameOf = (g, v) => (g.cards.length > 1 ? `${g.site.name} · ${v.zone.label}` : g.site.name);

function CheckCard({ item, onOpen }) {
  const { v, g } = item;
  const frame = latestFrame(v, g.data);
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [frame && frame.frame_url]);
  const figure = clearedFigure(v, g.data);
  return (
    <div id={`zone-${v.zone.id}`} className="scroll-mt-24 grid lg:grid-cols-12 gap-5 bg-ink text-white rounded-[20px] p-4 items-stretch">
      <div className="lg:col-span-5 relative min-h-[220px] rounded-[14px] overflow-hidden bg-[#2B2930]">
        {frame && !failed ? (
          <img src={frame.frame_url} alt="" onError={() => setFailed(true)} className="absolute inset-0 w-full h-full object-cover" />
        ) : (
          <span className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-white/50 text-sm">
            <Camera className="w-6 h-6" aria-hidden="true" />
            Latest camera frame
          </span>
        )}
        <span className="absolute left-3 top-3 rounded-full bg-white/90 px-2.5 py-1 text-xs font-bold text-ink">
          {v.zone.label}
          {v.latest ? ` · W${v.latest.week}` : ''}
        </span>
      </div>
      <div className="lg:col-span-7 flex flex-col gap-2.5 py-1 px-2">
        <div className="flex items-center justify-between gap-3">
          <span className="text-lg font-extrabold">{nameOf(g, v)}</span>
          <Info text={[v.reason, v.detail].filter(Boolean).join(' ')} dark />
        </div>
        <span className="self-start rounded-full bg-warn px-3 py-1 text-xs font-extrabold text-ink">{headline(v)}</span>
        <p className="mt-1.5 text-[34px] leading-tight font-extrabold tracking-tight">
          {figure.kind === 'none' ? figure.text : `${figure.text} cleared`}
        </p>
        <p className="text-[13px] text-white/60">
          {figure.kind === 'none' ? figure.sub : `since baseline · ${figure.sub}`}
          {v.ageDays != null && v.ageDays >= 0 ? ` · data ${daysText(v.ageDays)} old` : ''}
        </p>
        <button
          type="button"
          onClick={(e) => onOpen(v.zone.id, 'pct', null, e.currentTarget)}
          className={`mt-auto self-start rounded-full bg-lavender px-5 py-2.5 font-bold text-ink hover:opacity-90 transition ${FOCUS}`}
        >
          Open evidence →
        </button>
      </div>
    </div>
  );
}

// Small picture of the zone's latest camera frame, so each row is easy to recognise at a glance
function ZoneThumb({ v, data }) {
  const frame = latestFrame(v, data);
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [frame && frame.frame_url]);
  return (
    <span className="relative w-[4.5rem] h-12 rounded-lg overflow-hidden bg-canvas flex items-center justify-center">
      {frame && !failed ? (
        <img src={frame.frame_url} alt="" onError={() => setFailed(true)} className="absolute inset-0 w-full h-full object-cover" />
      ) : (
        <Camera className="w-4 h-4 text-muted" aria-hidden="true" />
      )}
    </span>
  );
}

function ZoneLine({ item, onOpen }) {
  const { v, g } = item;
  const figure = clearedFigure(v, g.data);
  const pct = v.current && v.current.pct != null ? v.current.pct : null;
  const bar = v.status === 'verified' ? 'bg-positive' : 'bg-accent';
  return (
    <div id={`zone-${v.zone.id}`} className="scroll-mt-24 flex items-center gap-3 bg-panel rounded-2xl pr-4">
      <button
        type="button"
        onClick={(e) => onOpen(v.zone.id, 'pct', null, e.currentTarget)}
        className={`flex-1 min-w-0 grid grid-cols-[4.5rem_minmax(0,13rem)_7rem_minmax(0,1fr)_4.5rem_9.5rem_1rem] items-center gap-4 rounded-2xl py-2.5 pl-3 text-left ${FOCUS}`}
      >
        <ZoneThumb v={v} data={g.data} />
        <span className="font-bold truncate">{nameOf(g, v)}</span>
        <span>
          <span className={`inline-block whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-bold ${CHIP[v.status]}`}>{headline(v)}</span>
        </span>
        {pct != null ? (
          <span className="h-2.5 rounded-full bg-line">
            <span className={`block h-2.5 rounded-full ${bar}`} style={{ width: `${Math.min(100, pct)}%` }} />
          </span>
        ) : (
          <span className="h-2.5 rounded-full bg-hatch" />
        )}
        <span className="text-right text-xl font-extrabold tabular-nums">{figure.kind === 'none' ? '—' : figure.text}</span>
        <span className="text-right text-xs text-muted">
          {v.latest ? `W${v.latest.week} · ${ageText(v)}` : 'no stored week'}
        </span>
        <ChevronRight className="w-4 h-4 text-muted" aria-hidden="true" />
      </button>
      <Info text={[v.reason, v.detail].filter(Boolean).join(' ')} />
    </div>
  );
}

// `sites` is [{ id, name, timeline }], the same shape ClearancePage takes
export default function SiteOverviewGroups({ sites }) {
  const loading = sites.some((s) => s.timeline.loading);
  const [now, setNow] = useState(() => new Date());
  const [filter, setFilter] = useState('all');
  const [searchParams] = useSearchParams();
  const linkedZone = searchParams.get('zone');
  const [opened, setOpened] = useState(null);
  const opener = useRef(null);
  const [announcement, setAnnouncement] = useState('');

  useEffect(() => {
    const tick = setInterval(() => setNow(new Date()), 60000);
    return () => clearInterval(tick);
  }, []);

  const openEvidence = (zoneId, metric, cameraId, button) => {
    opener.current = button;
    setOpened({ zoneId, metric, cameraId });
  };
  const closeEvidence = useCallback(() => {
    setOpened(null);
    if (opener.current && document.contains(opener.current)) opener.current.focus();
  }, []);

  const day = now.toDateString();
  const view = useMemo(() => {
    if (loading) return null;
    const groups = sites
      .filter((s) => s.timeline.data)
      .map((site) => {
        const data = toZones(site.timeline.data);
        return { site, data, cards: data.zones.map((zone) => evaluate(zone, data, now)) };
      });
    if (!groups.length) return null;
    const items = groups.flatMap((g) => g.cards.map((v) => ({ v, g })));
    return { groups, items };
  }, [sites, loading, day]);

  useEffect(() => {
    if (view && linkedZone) {
      document.getElementById(`zone-${linkedZone}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [!!view, linkedZone]);

  const active = FILTERS.find((f) => f.id === filter);
  const count = (f) => (view ? view.items.filter(({ v }) => matches(f, v)).length : 0);
  const choose = (f) => {
    setFilter(f.id);
    setAnnouncement(`Showing ${count(f)} of ${view.items.length}: ${f.label}.`);
  };

  const need = view ? view.items.filter(({ v }) => needsRto(v)).length : 0;
  const clearing = view ? view.items.filter(({ v }) => v.status === 'clearing').length : 0;
  const verified = view ? view.items.filter(({ v }) => v.status === 'verified').length : 0;
  const segments = [
    { n: need, bar: 'bg-warn', text: 'text-warn-ink', label: need === 1 ? 'needs an RTO' : 'need an RTO' },
    { n: clearing, bar: 'bg-accent', text: 'text-accent-ink', label: 'clearing' },
    { n: verified, bar: 'bg-positive', text: 'text-positive-ink', label: 'verified' },
  ].filter((s) => s.n > 0);

  const openedItem = opened && view ? view.items.find(({ v }) => v.zone.id === opened.zoneId) : null;

  return (
    <div className="flex flex-col gap-3">
      <section aria-labelledby="overview-title" className="bg-panel rounded-[20px] px-6 py-6">
        <p className="text-[13px] font-semibold text-muted">All sites</p>
        <h2 id="overview-title" className="mt-1.5 text-[34px] font-extrabold tracking-tight leading-tight">
          {loading ? (
            'Loading…'
          ) : need > 0 ? (
            <>
              <span className="text-warn-ink">
                {need} {need === 1 ? 'zone' : 'zones'}
              </span>{' '}
              {need === 1 ? 'needs' : 'need'} an RTO
            </>
          ) : (
            <span>Nothing needs an RTO today</span>
          )}
        </h2>
        {view && segments.length > 0 && (
          <div className="mt-4 flex gap-1.5">
            {segments.map((s) => (
              <div key={s.label} style={{ flexGrow: s.n, flexBasis: 0 }}>
                <div className={`h-3 rounded-md ${s.bar}`} />
                <p className={`mt-2 font-bold ${s.text}`}>
                  {s.n} {s.label}
                </p>
              </div>
            ))}
          </div>
        )}
        {view && (
          <p className="mt-2.5 text-xs text-muted">
            {view.items.length} camera views across {view.groups.length} zones
          </p>
        )}
      </section>

      {loading && (
        <div role="status" aria-label="Loading the site overview" className="space-y-3">
          <div className="h-60 rounded-[20px] bg-line motion-safe:animate-pulse" />
          <div className="h-14 rounded-2xl bg-line motion-safe:animate-pulse" />
          <div className="h-14 rounded-2xl bg-line motion-safe:animate-pulse" />
        </div>
      )}

      {sites
        .filter((s) => s.timeline.error)
        .map((s) => (
          <ErrorBox key={s.id} title={`Could not load ${s.name}`} error={s.timeline.error} />
        ))}

      {view && (
        <>
          <div role="group" aria-label="Filter zones" className="flex flex-wrap items-center gap-1.5 px-0.5 pt-1">
            <span className="mr-1 text-xs text-muted">Filter</span>
            {FILTERS.map((f) => {
              const n = count(f);
              const pressed = filter === f.id;
              if (f.highlight && n > 0 && !pressed) {
                return (
                  <button
                    key={f.id}
                    type="button"
                    aria-pressed="false"
                    onClick={() => choose(f)}
                    className={`flex items-center gap-1.5 rounded-full border-[1.5px] border-warn bg-warn/15 px-3 py-1.5 text-xs font-bold text-warn-ink ${FOCUS}`}
                  >
                    <span className="h-2 w-2 rounded-full bg-warn" />
                    {f.label}
                    <span className="rounded-full bg-warn px-1.5 text-ink">{n}</span>
                  </button>
                );
              }
              return (
                <button
                  key={f.id}
                  type="button"
                  aria-pressed={pressed}
                  onClick={() => choose(f)}
                  className={`flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold ${
                    pressed ? 'border-ink bg-ink text-white' : `border-line bg-panel ${n > 0 ? 'text-ink' : 'text-muted'}`
                  } ${FOCUS}`}
                >
                  {f.tone && <span className={`h-2 w-2 rounded-full ${pressed ? 'bg-white' : n > 0 ? DOT[f.tone] : 'bg-line'}`} />}
                  {f.label} {n}
                </button>
              );
            })}
            <span
              title="Needs a reported figure from the backend"
              className="rounded-full border border-dashed border-concrete px-3 py-1.5 text-xs text-muted"
            >
              False clear risk · not measured
            </span>
          </div>

          {view.items.length === 0 && <p className="text-sm text-ink">No stored week has reached the dashboard yet.</p>}

          {GROUPS.map((grp) => {
            const list = view.items.filter(({ v }) => grp.test(v) && matches(active, v));
            if (!list.length) return null;
            return (
              <section key={grp.id} aria-labelledby={`grp-${grp.id}`} className="flex flex-col gap-2">
                <div className="mt-3 mb-0.5 flex items-baseline gap-2.5">
                  <span className={`h-3 w-3 self-center rounded-full ${grp.dot}`} />
                  <h3 id={`grp-${grp.id}`} className="text-xl font-extrabold tracking-tight">
                    {grp.title}
                  </h3>
                  <span className={`text-xl font-extrabold ${grp.count}`}>{list.length}</span>
                  <span className="text-[13px] text-muted">{grp.sub}</span>
                </div>
                {list.map((item) =>
                  grp.id === 'check' ? (
                    <CheckCard key={item.v.zone.id} item={item} onOpen={openEvidence} />
                  ) : (
                    <ZoneLine key={item.v.zone.id} item={item} onOpen={openEvidence} />
                  ),
                )}
              </section>
            );
          })}
        </>
      )}

      {opened && openedItem && (
        <ZoneEvidenceDialog key={opened.zoneId} v={openedItem.v} data={openedItem.g.data} initial={opened} onClose={closeEvidence} />
      )}

      <div className="sr-only" role="status" aria-live="polite">
        {announcement}
      </div>
    </div>
  );
}

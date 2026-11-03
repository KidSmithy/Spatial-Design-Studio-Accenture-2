import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AlertTriangle, HardHat } from 'lucide-react';
import ErrorBox from './ErrorBox';
import ZoneCard, { FOCUS, STATUS_STYLE } from './ZoneCard';
import ZoneEvidenceDialog from './ZoneEvidenceDialog';
import { evaluate, needsRto, toZones } from '../clearanceModel.js';

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'need', label: 'Need an RTO', Icon: HardHat, test: needsRto },
  { id: 'mismatch', label: 'False clear risk', notMeasured: true },
  { id: 'unsure', label: 'Unsure', status: 'unsure' },
  { id: 'slipping', label: 'Slipping', status: 'slipping' },
  { id: 'clearing', label: 'Clearing', status: 'clearing' },
  { id: 'verified', label: 'Verified', status: 'verified' },
];
const matches = (f, v) => f.id === 'all' || (f.test ? f.test(v) : v.status === f.status);

// Today's date and time in the browser's own time zone, as "Mon 2 Nov 2026, 14:05"
const CLOCK = new Intl.DateTimeFormat('en-GB', {
  weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
function clockText(d) {
  const p = {};
  CLOCK.formatToParts(d).forEach((x) => {
    p[x.type] = x.value;
  });
  return `${p.weekday} ${p.day} ${p.month} ${p.year}, ${p.hour}:${p.minute}`;
}

export default function ClearancePage({ timeline }) {
  const [now, setNow] = useState(() => new Date());
  const [filter, setFilter] = useState('all');
  // A card named in the URL (?zone=cam1, from a camera on the site map) starts marked and is scrolled to once loaded
  const [searchParams] = useSearchParams();
  const linkedZone = searchParams.get('zone');
  // The card whose evidence dialog is open ({ zoneId, metric, cameraId }), and the last card opened, which stays marked
  const [opened, setOpened] = useState(null);
  const [selectedId, setSelectedId] = useState(linkedZone);
  const opener = useRef(null);
  const [announcement, setAnnouncement] = useState('');
  const announceTimer = useRef(null);

  const openEvidence = (zoneId, metric, cameraId, button) => {
    opener.current = button;
    setSelectedId(zoneId);
    setOpened({ zoneId, metric, cameraId });
  };
  // Focus goes back to the button that opened the dialog
  const closeEvidence = useCallback(() => {
    setOpened(null);
    if (opener.current && document.contains(opener.current)) opener.current.focus();
  }, []);

  useEffect(() => {
    const tick = setInterval(() => setNow(new Date()), 15000);
    return () => {
      clearInterval(tick);
      clearTimeout(announceTimer.current);
    };
  }, []);

  // Re-evaluated when the data or the calendar day changes (the age of the data), not on every clock tick
  const day = now.toDateString();
  const view = useMemo(() => {
    if (!timeline.data) return null;
    const data = toZones(timeline.data);
    return { data, cards: data.zones.map((zone) => evaluate(zone, data, now)) };
  }, [timeline.data, day]);

  // Cleared first, then set, so the same message is read out again
  const announce = (text) => {
    setAnnouncement('');
    clearTimeout(announceTimer.current);
    announceTimer.current = setTimeout(() => setAnnouncement(text), 30);
  };

  useEffect(() => {
    if (!view) return;
    const need = view.cards.filter(needsRto).length;
    announce(`Loaded ${view.cards.length} cards. ${need} need an RTO.`);
  }, [view]);

  const loaded = !!view;
  useEffect(() => {
    if (loaded && linkedZone) {
      document.getElementById(`zone-${linkedZone}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [loaded, linkedZone]);

  const choose = (f) => {
    setFilter(f.id);
    const shown = view.cards.filter((v) => matches(f, v)).length;
    announce(`Showing ${shown} of ${view.cards.length} cards: ${f.label}.`);
  };

  const active = FILTERS.find((f) => f.id === filter);
  const shown = view ? view.cards.filter((v) => matches(active, v)) : [];
  const latest = view && view.data.weeks.length ? view.data.weeks[view.data.weeks.length - 1] : null;
  const age = view && view.cards.length ? view.cards[0].ageDays : null;
  const openedCard = opened && view ? view.cards.find((v) => v.zone.id === opened.zoneId) : null;

  return (
    <div className="space-y-6">
      <section
        aria-labelledby="clearance-title"
        className="bg-panel border border-line rounded-xl p-4 shadow-sm flex flex-wrap items-end justify-between gap-3"
      >
        <div>
          <h2 id="clearance-title" className="text-lg font-bold text-ink tracking-tight">
            Site clearance, Lead RTO view
          </h2>
          <p className="text-xs font-mono text-muted-ink">
            <time dateTime={now.toISOString()}>{clockText(now)}</time>
          </p>
        </div>
        {latest && (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs font-mono">
            <dt className="text-muted-ink">Latest stored week</dt>
            <dd className="text-ink">
              Week {latest.week} · {latest.date}
            </dd>
            <dt className="text-muted-ink">Data age</dt>
            <dd className="text-ink">{age === 1 ? '1 day' : `${age} days`}</dd>
          </dl>
        )}
      </section>

      <section aria-labelledby="zones-title" className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="zones-title" className="text-base font-semibold text-ink">
            Zones
          </h3>
          <p className="text-xs font-mono text-muted-ink">Tap a number or a camera to see its view and clip.</p>
        </div>

        {timeline.loading && (
          <div role="status" aria-label="Loading the clearance view" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            <div className="h-96 rounded-xl bg-line motion-safe:animate-pulse" />
            <div className="h-96 rounded-xl bg-line motion-safe:animate-pulse" />
          </div>
        )}

        {timeline.error && <ErrorBox title="Could not load the clearance view" error={timeline.error} />}

        {view && (
          <>
            <div role="group" aria-label="Filter cards" className="flex flex-wrap gap-2">
              {FILTERS.map((f) => {
                if (f.notMeasured) {
                  return (
                    <button
                      key={f.id}
                      type="button"
                      aria-disabled="true"
                      aria-describedby="clearance-filter-note"
                      title="Needs a reported figure from the backend"
                      className={`min-h-11 inline-flex items-center gap-2 px-3 rounded-lg border border-dashed border-concrete bg-hatch text-sm text-ink cursor-not-allowed ${FOCUS}`}
                    >
                      <AlertTriangle className="w-4 h-4 text-muted-ink" aria-hidden="true" />
                      <span>{f.label}</span>
                      <span className="text-xs font-mono font-semibold">not measured</span>
                    </button>
                  );
                }
                const pressed = filter === f.id;
                const style = f.status ? STATUS_STYLE[f.status] : null;
                const Icon = f.Icon || (style && style.Icon);
                const count = view.cards.filter((v) => matches(f, v)).length;
                return (
                  <button
                    key={f.id}
                    type="button"
                    aria-pressed={pressed}
                    onClick={() => choose(f)}
                    className={`min-h-11 inline-flex items-center gap-2 px-3 rounded-lg border text-sm transition ${
                      pressed ? 'bg-accent-ink border-accent-ink text-white' : 'bg-panel border-line text-ink hover:border-accent'
                    } ${FOCUS}`}
                  >
                    {Icon && (
                      <Icon className={`w-4 h-4 ${pressed ? 'text-white' : style ? style.icon : 'text-accent-ink'}`} aria-hidden="true" />
                    )}
                    <b className="text-base tabular-nums">{count}</b>
                    <span>{f.label}</span>
                  </button>
                );
              })}
            </div>
            <p id="clearance-filter-note" className="text-xs font-mono text-muted-ink">
              Need an RTO counts slipping, unsure and false clear risk cards. False clear risk is not measured yet: the data has
              no reported figure.
            </p>

            {view.cards.length === 0 && (
              <p className="text-sm text-ink">No stored week has reached the dashboard yet. Nothing is verified.</p>
            )}
            {view.cards.length > 0 && shown.length === 0 && <p className="text-sm text-ink">No card matches this filter.</p>}

            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {shown.map((v) => (
                <ZoneCard
                  key={v.zone.id}
                  v={v}
                  data={view.data}
                  selected={selectedId === v.zone.id}
                  onOpen={openEvidence}
                />
              ))}
            </div>

            <p className="text-xs font-mono text-muted-ink">
              Each card is one camera's view until the data has zones. Rule values are mock and still to be agreed.
            </p>
          </>
        )}
      </section>

      {opened && openedCard && (
        <ZoneEvidenceDialog key={opened.zoneId} v={openedCard} data={view.data} initial={opened} onClose={closeEvidence} />
      )}

      <div className="sr-only" role="status" aria-live="polite">
        {announcement}
      </div>
    </div>
  );
}

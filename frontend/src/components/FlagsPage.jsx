import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, CheckCircle2, MessageSquare, RotateCcw, MapPin, Camera, RefreshCw, Bot, Monitor,
  ThumbsUp, XCircle, PauseCircle, ImagePlus, FileText,
} from 'lucide-react';
import { api } from '../api';
import ErrorBox from './ErrorBox';

// Flags are shared with the Lead RTO's Telegram bot. Every status change, note and photo made
// here or in Telegram is stored in Supabase and shown on both; the page polls every 15 s.

const POLL_MS = 15000;
const NAME_KEY = 'rtoName';

const TYPE_LABEL = {
  velocity: 'Progress too fast / slow',
  low_confidence: 'Low AI confidence',
  obstruction: 'Camera blocked',
  debris: 'Debris not cleared',
  site_report: 'On-site report',
  payment_mismatch: 'Payment check',
  dispute: 'Dispute',
};

const SEVERITY_DOT = { critical: 'bg-critical', warning: 'bg-warn', info: 'bg-concrete' };

const STATUS = {
  open: { label: 'Open', cls: 'bg-critical/10 text-critical', icon: AlertTriangle },
  acknowledged: { label: 'Acknowledged', cls: 'bg-accent/10 text-accent-ink', icon: ThumbsUp },
  disputed: { label: 'Disputed', cls: 'bg-warn/15 text-warn-ink', icon: XCircle },
  deferred: { label: 'Deferred', cls: 'bg-concrete/20 text-muted-ink', icon: PauseCircle },
  resolved: { label: 'Resolved', cls: 'bg-positive/10 text-positive', icon: CheckCircle2 },
};

// Which actions each status allows (same rules as backend/services/flag_service.py).
const ACTIONS = {
  open: ['acknowledge', 'dispute', 'defer', 'resolve'],
  acknowledged: ['dispute', 'defer', 'resolve'],
  disputed: ['acknowledge', 'defer', 'resolve'],
  deferred: ['acknowledge', 'dispute', 'resolve'],
  resolved: ['reopen'],
};

const ACTION = {
  acknowledge: { label: 'Acknowledge', icon: ThumbsUp, verb: 'acknowledged', cls: 'text-accent-ink' },
  dispute: { label: 'Dispute', icon: XCircle, verb: 'disputed', cls: 'text-warn-ink' },
  defer: { label: 'Defer', icon: PauseCircle, verb: 'deferred', cls: 'text-muted-ink' },
  resolve: { label: 'Resolve', icon: CheckCircle2, verb: 'resolved', cls: 'text-positive' },
  reopen: { label: 'Reopen', icon: RotateCcw, verb: 'reopened', cls: 'text-critical' },
  note: { label: 'Note', icon: MessageSquare, verb: 'noted', cls: 'text-accent-ink' },
};

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace('T', ' ');
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function day(iso) {
  if (!iso) return '';
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
}

function readName() {
  try {
    return localStorage.getItem(NAME_KEY) || '';
  } catch {
    return '';
  }
}

function SourceBadge({ source }) {
  const tg = source === 'telegram';
  const Icon = tg ? Bot : Monitor;
  return (
    <span className="inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-wide text-muted">
      <Icon className="w-3 h-3" />
      {tg ? 'Telegram' : 'Dashboard'}
    </span>
  );
}

function StatusBadge({ flag }) {
  const s = STATUS[flag.status] || STATUS.open;
  const Icon = s.icon;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${s.cls}`}>
      <Icon className="w-3 h-3" />
      {s.label}
      {flag.status === 'deferred' && flag.deferred_until ? ` till ${day(flag.deferred_until)}` : ''}
    </span>
  );
}

function zoneName(zones, id) {
  return zones.find((z) => z.id === id)?.name || (id ? id.split('-').pop().toUpperCase() : null);
}

function FlagRow({ flag, zones, selected, onSelect }) {
  return (
    <button
      type="button"
      onClick={() => onSelect(flag.id)}
      className={`w-full text-left p-3 rounded-lg border transition flex gap-3 ${
        selected ? 'border-accent bg-accent/5' : 'border-line bg-panel hover:border-accent/50'
      }`}
    >
      <span className={`mt-1.5 w-2 h-2 rounded-full flex-shrink-0 ${SEVERITY_DOT[flag.severity] || 'bg-concrete'}`} />
      <span className="min-w-0 flex-1 space-y-1">
        <span className="flex flex-wrap items-center gap-2 text-[11px] font-mono text-muted">
          <span className="font-bold text-ink">#{flag.id}</span>
          <span>{TYPE_LABEL[flag.type] || flag.type}</span>
          {flag.week != null && <span>Wk {flag.week}</span>}
          {flag.zone_id && <span className="inline-flex items-center gap-0.5"><MapPin className="w-3 h-3" />{zoneName(zones, flag.zone_id)}</span>}
          {flag.photo_count > 0 && <span className="inline-flex items-center gap-0.5"><Camera className="w-3 h-3" />{flag.photo_count}</span>}
        </span>
        <span className="block text-sm text-ink line-clamp-2">{flag.message}</span>
        <StatusBadge flag={flag} />
      </span>
    </button>
  );
}

function Photo({ upload }) {
  if (!upload.url) return null;
  return (
    <a href={upload.url} target="_blank" rel="noreferrer" className="block group">
      <img src={upload.url} alt={upload.note || `Photo from ${upload.uploaded_by_name}`}
        className="h-28 w-full rounded-lg border border-line object-cover group-hover:border-accent" />
      <span className="block text-[10px] text-muted mt-0.5 truncate">
        {upload.drawing_ref ? `${upload.drawing_ref} · ` : ''}{upload.uploaded_by_name}, {when(upload.created_at)}
      </span>
    </a>
  );
}

function ActionForm({ action, flag, busy, onSubmit, onCancel, onPhoto, photos }) {
  const [reason, setReason] = useState('');
  const [value, setValue] = useState('');
  const [until, setUntil] = useState('');
  const today = new Date().toISOString().slice(0, 10);
  const needsReason = ['dispute', 'defer', 'resolve', 'note'].includes(action);
  const prompt = {
    acknowledge: 'Optional note',
    dispute: 'Why is the AI reading wrong?',
    defer: "Why can't it be fixed yet?",
    resolve: 'What was done?',
    reopen: 'Why reopen? (optional)',
    note: 'Note',
  }[action];
  const missing = (needsReason && !reason.trim()) || (action === 'defer' && !until) || (action === 'resolve' && photos < 1);

  return (
    <div className="space-y-2 rounded-lg border border-line bg-canvas p-3">
      <p className="text-xs font-semibold text-ink">{ACTION[action].label} #{flag.id}</p>
      {action === 'defer' && (
        <label className="block text-xs text-muted">Expected fix date
          <input type="date" min={today} value={until} onChange={(e) => setUntil(e.target.value)}
            className="mt-1 block rounded-lg border border-line bg-panel px-2 py-1 text-sm text-ink" />
        </label>
      )}
      <textarea value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} rows={2} placeholder={prompt}
        className="w-full text-sm rounded-lg border border-line bg-panel p-2 focus:outline-none focus:border-accent" />
      {action === 'dispute' && (
        <label className="block text-xs text-muted">Corrected value, % (optional; the AI reading is kept)
          <input type="number" min="0" max="100" step="0.1" value={value} onChange={(e) => setValue(e.target.value)}
            className="mt-1 block w-28 rounded-lg border border-line bg-panel px-2 py-1 text-sm text-ink" />
        </label>
      )}
      {action === 'resolve' && (
        <div className="text-xs">
          {photos > 0
            ? <span className="text-positive">{photos} photo{photos === 1 ? '' : 's'} on this flag.</span>
            : <span className="text-warn-ink">Resolving needs at least one photo of the fixed area.</span>}{' '}
          <button type="button" onClick={onPhoto} className="underline text-accent-ink">Add photo</button>
        </div>
      )}
      <div className="flex gap-2">
        <button type="button" disabled={busy || missing}
          onClick={() => onSubmit({ reason: reason.trim() || null, corrected_value: value === '' ? null : Number(value), deferred_until: until || null })}
          className="px-3 py-1.5 rounded-lg bg-accent text-white text-sm font-medium disabled:opacity-50">
          {ACTION[action].label}
        </button>
        <button type="button" onClick={onCancel} className="px-3 py-1.5 rounded-lg border border-line text-sm text-ink hover:bg-line">
          Cancel
        </button>
      </div>
    </div>
  );
}

function FlagDetail({ siteId, flag, zones, name, onChanged }) {
  const [history, setHistory] = useState({ data: null, error: null });
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const fileRef = useRef(null);

  const load = useCallback(async () => {
    try {
      setHistory({ data: await api(`/api/sites/${siteId}/flags/${flag.id}/history`), error: null });
    } catch (error) {
      setHistory({ data: null, error });
    }
  }, [siteId, flag.id]);

  useEffect(() => {
    setForm(null);
    setResult(null);
    load();
  }, [load, flag.status, flag.status_changed_at, flag.photo_count]);

  const act = async (action, body) => {
    setBusy(true);
    setResult(null);
    try {
      const data = await api(`/api/sites/${siteId}/flags/${flag.id}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ author: name, ...body }),
      });
      setForm(null);
      setResult({ ok: true, text: data.notified ? `Saved. ${data.notified} Lead RTO${data.notified === 1 ? '' : 's'} told on Telegram.` : 'Saved.' });
      await load();
      onChanged();
    } catch (error) {
      setResult({ ok: false, text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const upload = async (file) => {
    if (!file) return;
    setBusy(true);
    setResult(null);
    const fd = new FormData();
    fd.append('file', file);
    fd.append('author', name);
    fd.append('flag_id', String(flag.id));
    try {
      const res = await fetch(`/api/sites/${siteId}/uploads`, { method: 'POST', body: fd });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `Upload failed (${res.status})`);
      setResult({ ok: true, text: 'Photo added.' });
      await load();
      onChanged();
    } catch (error) {
      setResult({ ok: false, text: error.message });
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const noName = !name.trim();
  const events = history.data?.events || [];
  const uploads = history.data?.uploads || [];
  const photos = uploads.filter((u) => u.url);
  const timeline = [
    ...events.map((e) => ({ kind: 'event', at: e.created_at, item: e })),
    ...uploads.map((u) => ({ kind: 'upload', at: u.created_at, item: u })),
  ].sort((a, b) => String(a.at).localeCompare(String(b.at)));

  return (
    <div className="bg-panel border border-line rounded-xl p-5 space-y-4">
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
          <span className="font-bold text-ink">#{flag.id}</span>
          <span className="text-muted">{TYPE_LABEL[flag.type] || flag.type}</span>
          {flag.week != null && <span className="text-muted">Week {flag.week}</span>}
          {flag.zone_id && <span className="inline-flex items-center gap-1 text-muted"><MapPin className="w-3 h-3" />{zoneName(zones, flag.zone_id)}</span>}
          <StatusBadge flag={flag} />
        </div>
        <p className="text-sm text-ink leading-relaxed">{flag.message}</p>
        <p className="text-[11px] text-muted">
          {flag.created_by_name ? `Reported by ${flag.created_by_name}` : flag.type === 'site_report' ? 'On-site report' : 'Raised by the system'} · {when(flag.created_at)}
        </p>
      </div>

      {flag.status === 'disputed' && (
        <div className="rounded-lg bg-warn/10 px-3 py-2 text-sm">
          <span className="font-semibold text-warn-ink">Disputed{flag.status_changed_by ? ` by ${flag.status_changed_by}` : ''}:</span>{' '}
          <span className="italic">“{flag.dispute_reason}”</span>
          {flag.corrected_value != null && <span className="block text-ink">RTO's figure: <b>{flag.corrected_value}%</b> (the AI reading is kept)</span>}
        </div>
      )}
      {flag.status === 'deferred' && (
        <div className="rounded-lg bg-concrete/15 px-3 py-2 text-sm">
          <span className="font-semibold text-muted-ink">Deferred until {day(flag.deferred_until)}:</span>{' '}
          <span className="italic">“{flag.defer_reason}”</span>
        </div>
      )}
      {flag.status === 'resolved' && (
        <div className="rounded-lg bg-positive/10 px-3 py-2 text-sm text-positive">
          Resolved{flag.status_changed_by && flag.status_changed_by !== 'system' ? ` by ${flag.status_changed_by}` : ' automatically (no longer applies)'}
          {flag.resolution_note && <span className="block italic text-ink/80">“{flag.resolution_note}”</span>}
        </div>
      )}

      {photos.length > 0 && (
        <div>
          <h4 className="text-xs font-bold uppercase tracking-wide text-muted mb-2">Photos ({photos.length})</h4>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">{photos.map((u) => <Photo key={u.id} upload={u} />)}</div>
        </div>
      )}

      <div>
        <h4 className="text-xs font-bold uppercase tracking-wide text-muted mb-2">History</h4>
        {history.error && <ErrorBox error={history.error} />}
        {history.data && timeline.length === 0 && <p className="text-xs text-muted">No updates yet.</p>}
        <ol className="space-y-2">
          {timeline.map(({ kind, item }) => {
            if (kind === 'upload') {
              return (
                <li key={`u${item.id}`} className="flex gap-2 text-sm">
                  {item.url ? <Camera className="w-4 h-4 mt-0.5 flex-shrink-0 text-accent-ink" /> : <FileText className="w-4 h-4 mt-0.5 flex-shrink-0 text-accent-ink" />}
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-ink">{item.uploaded_by_name}</span>
                      <span className="text-muted text-xs">added a {item.url ? 'photo' : 'note'}{item.drawing_ref ? ` · ${item.drawing_ref}` : ''}</span>
                      <SourceBadge source={item.source} />
                      <span className="text-[11px] text-muted">{when(item.created_at)}</span>
                    </div>
                    {item.note && <p className="text-ink/90">{item.note}</p>}
                  </div>
                </li>
              );
            }
            const a = ACTION[item.action] || ACTION.note;
            const Icon = a.icon;
            return (
              <li key={`e${item.id}`} className="flex gap-2 text-sm">
                <Icon className={`w-4 h-4 mt-0.5 flex-shrink-0 ${a.cls}`} />
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-ink">{item.actor_name}</span>
                    <span className="text-muted text-xs">
                      {a.verb}{item.deferred_until ? ` until ${day(item.deferred_until)}` : ''}
                      {item.corrected_value != null ? ` · says ${item.corrected_value}%` : ''}
                    </span>
                    <SourceBadge source={item.source} />
                    <span className="text-[11px] text-muted">{when(item.created_at)}</span>
                  </div>
                  {item.reason && <p className="text-ink/90">{item.reason}</p>}
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="space-y-2 border-t border-line pt-4">
        <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" className="hidden"
          onChange={(e) => upload(e.target.files?.[0])} />
        {form ? (
          <ActionForm action={form} flag={flag} busy={busy} photos={photos.length}
            onSubmit={(body) => act(form, body)} onCancel={() => setForm(null)} onPhoto={() => fileRef.current?.click()} />
        ) : (
          <div className="flex flex-wrap gap-2">
            {(ACTIONS[flag.status] || []).map((key) => {
              const a = ACTION[key];
              const Icon = a.icon;
              return (
                <button key={key} type="button" disabled={busy || noName}
                  onClick={() => (key === 'acknowledge' ? act('acknowledge', {}) : setForm(key))}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-line text-sm font-medium text-ink hover:bg-line disabled:opacity-50">
                  <Icon className={`w-4 h-4 ${a.cls}`} /> {a.label}
                </button>
              );
            })}
            <button type="button" disabled={busy || noName} onClick={() => setForm('note')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-line text-sm font-medium text-ink hover:bg-line disabled:opacity-50">
              <MessageSquare className="w-4 h-4 text-accent-ink" /> Note
            </button>
            <button type="button" disabled={busy || noName} onClick={() => fileRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-line text-sm font-medium text-ink hover:bg-line disabled:opacity-50">
              <ImagePlus className="w-4 h-4 text-accent-ink" /> Add photo
            </button>
          </div>
        )}
        {noName && <p className="text-xs text-warn-ink">Enter your name at the top first, so the Lead RTOs know who acted.</p>}
        {result && <p className={`text-xs ${result.ok ? 'text-positive' : 'text-critical'}`}>{result.text}</p>}
      </div>
    </div>
  );
}

function SiteUpdates({ siteId, zones, zoneFilter }) {
  const [state, setState] = useState({ data: null, error: null });
  const load = useCallback(async () => {
    const q = new URLSearchParams({ general_only: 'true', limit: '24' });
    if (zoneFilter) q.set('zone_id', zoneFilter);
    try {
      setState({ data: await api(`/api/sites/${siteId}/uploads?${q}`), error: null });
    } catch (error) {
      setState({ data: null, error });
    }
  }, [siteId, zoneFilter]);
  useEffect(() => {
    load();
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, [load]);

  return (
    <section aria-label="Site updates" className="bg-panel border border-line rounded-xl p-4 space-y-3">
      <h3 className="text-xs font-bold uppercase tracking-wide text-muted">
        Site updates from the Lead RTO{zoneFilter ? ` · ${zoneName(zones, zoneFilter)}` : ''}
      </h3>
      {state.error && <ErrorBox error={state.error} />}
      {state.data && state.data.length === 0 && <p className="text-xs text-muted">Nothing yet. Photos sent to the bot appear here.</p>}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
        {(state.data || []).map((u) => (
          <div key={u.id} className="text-xs space-y-1">
            {u.url ? <Photo upload={u} /> : (
              <div className="h-28 rounded-lg border border-line bg-canvas p-2 overflow-hidden text-ink">{u.note}</div>
            )}
            <span className="block text-muted truncate">
              {u.zone_id ? zoneName(zones, u.zone_id) : 'Whole site'}{u.url && u.note ? ` · ${u.note}` : ''}
            </span>
          </div>
        ))}
      </div>
    </section>
  );
}

export default function FlagsPage({ siteId }) {
  const [flags, setFlags] = useState({ data: null, error: null, loading: true });
  const [zones, setZones] = useState([]);
  const [activity, setActivity] = useState([]);
  const [view, setView] = useState('active');
  const [zoneFilter, setZoneFilter] = useState('');
  const [selectedId, setSelectedId] = useState(null);
  const [name, setName] = useState(readName);

  const load = useCallback(async () => {
    try {
      const [all, events] = await Promise.all([
        api(`/api/sites/${siteId}/flags?include_resolved=true`),
        api(`/api/sites/${siteId}/flag-events?limit=20`),
      ]);
      setFlags({ data: all, error: null, loading: false });
      setActivity(events);
    } catch (error) {
      setFlags((prev) => ({ data: prev.data, error, loading: false }));
    }
  }, [siteId]);

  useEffect(() => {
    api(`/api/sites/${siteId}/zones`).then(setZones).catch(() => setZones([]));
  }, [siteId]);

  useEffect(() => {
    load();
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, [load]);

  const saveName = (v) => {
    setName(v);
    try {
      localStorage.setItem(NAME_KEY, v);
    } catch {
      /* private window: keep it for this visit only */
    }
  };

  const all = useMemo(() => (flags.data || []).filter((f) => !zoneFilter || f.zone_id === zoneFilter), [flags.data, zoneFilter]);
  const counts = useMemo(() => {
    const c = { active: 0 };
    all.forEach((f) => {
      c[f.status] = (c[f.status] || 0) + 1;
      if (f.status !== 'resolved') c.active += 1;
    });
    return c;
  }, [all]);
  const shown = all
    .filter((f) => (view === 'active' ? f.status !== 'resolved' : f.status === view))
    .sort((a, b) => String(b.status_changed_at || b.created_at).localeCompare(String(a.status_changed_at || a.created_at)));
  const selected = (flags.data || []).find((f) => f.id === selectedId) || shown[0] || null;
  const byId = useMemo(() => Object.fromEntries((flags.data || []).map((f) => [f.id, f])), [flags.data]);
  const tabs = [['active', 'Active'], ['open', 'Open'], ['acknowledged', 'Acknowledged'], ['disputed', 'Disputed'],
    ['deferred', 'Deferred'], ['resolved', 'Resolved']];

  return (
    <section aria-label="Flags" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-ink tracking-tight">Flags</h2>
          <p className="text-xs text-muted">
            Shared with the Lead RTO's Telegram bot: actions, notes and photos from site appear here, and actions here are messaged to them.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="zone-filter" className="text-xs text-muted">Zone</label>
          <select id="zone-filter" value={zoneFilter} onChange={(e) => { setZoneFilter(e.target.value); setSelectedId(null); }}
            className="text-sm rounded-lg border border-line bg-panel px-2 py-1">
            <option value="">All zones</option>
            {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
          </select>
          <label htmlFor="rto-name" className="text-xs text-muted">Posting as</label>
          <input id="rto-name" value={name} onChange={(e) => saveName(e.target.value)} maxLength={80} placeholder="Your name"
            className="text-sm rounded-lg border border-line bg-panel px-2 py-1 w-36 focus:outline-none focus:border-accent" />
          <button type="button" onClick={load} title="Reload flags" className="p-1.5 rounded-lg bg-panel hover:bg-line border border-line text-ink">
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {flags.error && <ErrorBox error={flags.error} />}

      <div className="flex flex-wrap gap-1 p-1 rounded-lg bg-canvas border border-line text-sm w-fit">
        {tabs.map(([id, label]) => (
          <button key={id} type="button" onClick={() => { setView(id); setSelectedId(null); }}
            className={`px-3 py-1 rounded-md font-medium ${view === id ? 'bg-accent text-white' : 'text-muted hover:text-ink'}`}>
            {label} ({counts[id] || 0})
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-4 space-y-2 max-h-[75vh] overflow-y-auto pr-1">
          {flags.loading && <p className="text-xs text-muted">Loading flags…</p>}
          {!flags.loading && shown.length === 0 && <p className="text-sm text-muted">No flags here.</p>}
          {shown.map((f) => <FlagRow key={f.id} flag={f} zones={zones} selected={selected?.id === f.id} onSelect={setSelectedId} />)}
        </div>

        <div className="lg:col-span-5">
          {selected ? (
            <FlagDetail siteId={siteId} flag={selected} zones={zones} name={name} onChanged={load} />
          ) : (
            <div className="bg-panel border border-line rounded-xl p-5 text-sm text-muted">Pick a flag to see its history.</div>
          )}
        </div>

        <aside className="lg:col-span-3 bg-panel border border-line rounded-xl p-4 space-y-3 h-fit">
          <h3 className="text-xs font-bold uppercase tracking-wide text-muted">Recent activity</h3>
          {activity.length === 0 && <p className="text-xs text-muted">Nothing yet. Actions from Telegram appear here.</p>}
          <ol className="space-y-3">
            {activity.map((ev) => {
              const a = ACTION[ev.action] || ACTION.note;
              return (
                <li key={ev.id}>
                  <button type="button"
                    onClick={() => { const f = byId[ev.flag_id]; if (f) { setView(f.status === 'resolved' ? 'resolved' : 'active'); setZoneFilter(''); setSelectedId(f.id); } }}
                    className="text-left w-full text-xs hover:bg-canvas rounded p-1 -m-1">
                    <span className="font-semibold text-ink">{ev.actor_name}</span>{' '}
                    <span className={a.cls}>{a.verb}</span>{' '}
                    <span className="font-mono text-ink">#{ev.flag_id}</span>
                    {ev.reason && <span className="block text-muted italic truncate">“{ev.reason}”</span>}
                    <span className="flex items-center gap-2 mt-0.5"><SourceBadge source={ev.source} /><span className="text-muted">{when(ev.created_at)}</span></span>
                  </button>
                </li>
              );
            })}
          </ol>
        </aside>
      </div>

      <SiteUpdates siteId={siteId} zones={zones} zoneFilter={zoneFilter} />
    </section>
  );
}

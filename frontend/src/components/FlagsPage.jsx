import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, MessageSquare, RotateCcw, Send, MapPin, Camera, RefreshCw, Bot, Monitor } from 'lucide-react';
import { api } from '../api';
import ErrorBox from './ErrorBox';

// Flags are shared with the Telegram bot: anything resolved, reopened or commented on here is
// messaged to the site's RTOs, and anything they do in Telegram shows up here (polled every 15 s).

const POLL_MS = 15000;
const NAME_KEY = 'rtoName';

const TYPE_LABEL = {
  velocity: 'Progress anomaly',
  payment_mismatch: 'Payment check',
  obstruction: 'Camera blocked',
  site_report: 'On-site report',
  dispute: 'Dispute',
};

const SEVERITY = {
  critical: { dot: 'bg-critical', text: 'text-critical', label: 'Critical' },
  warning: { dot: 'bg-warn', text: 'text-warn-ink', label: 'Warning' },
  info: { dot: 'bg-concrete', text: 'text-muted-ink', label: 'Info' },
};

const ACTION = {
  resolved: { icon: CheckCircle2, text: 'resolved', cls: 'text-positive' },
  reopened: { icon: RotateCcw, text: 'reopened', cls: 'text-warn-ink' },
  comment: { icon: MessageSquare, text: 'commented', cls: 'text-accent-ink' },
};

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace('T', ' ');
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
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

function FlagRow({ flag, selected, onSelect }) {
  const sev = SEVERITY[flag.severity] || SEVERITY.info;
  return (
    <button
      type="button"
      onClick={() => onSelect(flag.id)}
      className={`w-full text-left p-3 rounded-lg border transition flex gap-3 ${
        selected ? 'border-accent bg-accent/5' : 'border-line bg-panel hover:border-accent/50'
      }`}
    >
      <span className={`mt-1.5 w-2 h-2 rounded-full flex-shrink-0 ${flag.resolved ? 'bg-positive' : sev.dot}`} />
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2 text-[11px] font-mono text-muted">
          <span className="font-bold text-ink">#{flag.id}</span>
          {flag.week != null && <span>Week {flag.week}</span>}
          <span>{TYPE_LABEL[flag.type] || flag.type}</span>
          {flag.photo_url && <Camera className="w-3 h-3" />}
        </span>
        <span className="block text-sm text-ink mt-0.5 line-clamp-2">{flag.message}</span>
        {flag.resolved && (
          <span className="block text-[11px] text-positive mt-1">
            Resolved{flag.resolved_by_name ? ` by ${flag.resolved_by_name}` : ' automatically'} · {when(flag.resolved_at)}
          </span>
        )}
      </span>
    </button>
  );
}

function FlagDetail({ siteId, flag, name, onChanged }) {
  const [thread, setThread] = useState({ data: null, error: null });
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);

  const loadThread = useCallback(async () => {
    try {
      const data = await api(`/api/sites/${siteId}/flags/${flag.id}/updates`);
      setThread({ data, error: null });
    } catch (error) {
      setThread({ data: null, error });
    }
  }, [siteId, flag.id]);

  useEffect(() => {
    setNote('');
    setResult(null);
    loadThread();
  }, [loadThread, flag.updated_at, flag.resolved]);

  const act = async (action) => {
    setBusy(true);
    setResult(null);
    try {
      const data = await api(`/api/sites/${siteId}/flags/${flag.id}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ author: name, note: note.trim() || null }),
      });
      setNote('');
      setResult({ ok: true, text: data.notified ? `Sent to ${data.notified} RTO${data.notified === 1 ? '' : 's'} on Telegram.` : 'Saved. No other RTOs on Telegram for this site.' });
      await loadThread();
      onChanged();
    } catch (error) {
      setResult({ ok: false, text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const sev = SEVERITY[flag.severity] || SEVERITY.info;
  const noName = !name.trim();

  return (
    <div className="bg-panel border border-line rounded-xl p-5 space-y-4">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
          <span className="font-bold text-ink">#{flag.id}</span>
          <span className={sev.text}>{sev.label}</span>
          <span className="text-muted">{TYPE_LABEL[flag.type] || flag.type}</span>
          {flag.week != null && <span className="text-muted">Week {flag.week}</span>}
          {flag.zone_id && (
            <span className="inline-flex items-center gap-1 text-muted">
              <MapPin className="w-3 h-3" />
              {flag.zone_id.split('-').pop().toUpperCase()}
            </span>
          )}
        </div>
        <p className="text-sm text-ink leading-relaxed">{flag.message}</p>
        <p className="text-[11px] text-muted">
          {flag.created_by_name ? `Reported by ${flag.created_by_name} on Telegram` : flag.source === 'system' ? 'Raised by the system' : 'On-site report'} · {when(flag.created_at)}
        </p>
      </div>

      {flag.photo_url && (
        <a href={flag.photo_url} target="_blank" rel="noreferrer" className="block">
          <img src={flag.photo_url} alt={`Photo attached to flag ${flag.id}`} className="max-h-56 rounded-lg border border-line object-cover" />
        </a>
      )}

      <div className={`rounded-lg px-3 py-2 text-sm flex items-start gap-2 ${flag.resolved ? 'bg-positive/10 text-positive' : 'bg-critical/10 text-critical'}`}>
        {flag.resolved ? <CheckCircle2 className="w-4 h-4 mt-0.5" /> : <AlertTriangle className="w-4 h-4 mt-0.5" />}
        <span>
          {flag.resolved ? `Resolved${flag.resolved_by_name ? ` by ${flag.resolved_by_name}` : ' automatically (no longer applies)'}` : 'Open'}
          {flag.resolution_note && <span className="block text-ink/80 italic">“{flag.resolution_note}”</span>}
        </span>
      </div>

      <div>
        <h4 className="text-xs font-bold uppercase tracking-wide text-muted mb-2">Conversation</h4>
        {thread.error && <ErrorBox error={thread.error} />}
        {thread.data && thread.data.length === 0 && <p className="text-xs text-muted">No updates yet.</p>}
        <ol className="space-y-2">
          {(thread.data || []).map((u) => {
            const a = ACTION[u.action] || ACTION.comment;
            const Icon = a.icon;
            return (
              <li key={u.id} className="flex gap-2 text-sm">
                <Icon className={`w-4 h-4 mt-0.5 flex-shrink-0 ${a.cls}`} />
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-ink">{u.author_name}</span>
                    <span className="text-muted text-xs">{a.text}</span>
                    <SourceBadge source={u.source} />
                    <span className="text-[11px] text-muted">{when(u.created_at)}</span>
                  </div>
                  {u.note && <p className="text-ink/90">{u.note}</p>}
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="space-y-2 border-t border-line pt-4">
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={500}
          rows={2}
          placeholder={flag.resolved ? 'Why reopen? (optional)' : 'Note: what was done, or what is needed'}
          className="w-full text-sm rounded-lg border border-line bg-canvas p-2 focus:outline-none focus:border-accent"
        />
        <div className="flex flex-wrap gap-2">
          {flag.resolved ? (
            <button type="button" disabled={busy || noName} onClick={() => act('reopen')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-warn text-white text-sm font-medium disabled:opacity-50">
              <RotateCcw className="w-4 h-4" /> Reopen
            </button>
          ) : (
            <button type="button" disabled={busy || noName} onClick={() => act('resolve')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-positive text-white text-sm font-medium disabled:opacity-50">
              <CheckCircle2 className="w-4 h-4" /> Resolve
            </button>
          )}
          <button type="button" disabled={busy || noName || !note.trim()} onClick={() => act('comment')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-line text-ink text-sm font-medium hover:bg-line disabled:opacity-50">
            <Send className="w-4 h-4" /> Comment
          </button>
        </div>
        {noName && <p className="text-xs text-warn-ink">Enter your name at the top first, so RTOs know who posted.</p>}
        {result && <p className={`text-xs ${result.ok ? 'text-positive' : 'text-critical'}`}>{result.text}</p>}
      </div>
    </div>
  );
}

export default function FlagsPage({ siteId }) {
  const [flags, setFlags] = useState({ data: null, error: null, loading: true });
  const [activity, setActivity] = useState([]);
  const [view, setView] = useState('open');
  const [selectedId, setSelectedId] = useState(null);
  const [name, setName] = useState(readName);

  const load = useCallback(async () => {
    try {
      const [all, updates] = await Promise.all([
        api(`/api/sites/${siteId}/flags?include_resolved=true`),
        api(`/api/sites/${siteId}/flag-updates?limit=20`),
      ]);
      setFlags({ data: all, error: null, loading: false });
      setActivity(updates);
    } catch (error) {
      setFlags((prev) => ({ data: prev.data, error, loading: false }));
    }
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

  const open = useMemo(() => (flags.data || []).filter((f) => !f.resolved), [flags.data]);
  const resolved = useMemo(
    () => (flags.data || []).filter((f) => f.resolved).sort((a, b) => String(b.resolved_at).localeCompare(String(a.resolved_at))),
    [flags.data],
  );
  const shown = view === 'open' ? open : resolved;
  const selected = (flags.data || []).find((f) => f.id === selectedId) || shown[0] || null;
  const byId = useMemo(() => Object.fromEntries((flags.data || []).map((f) => [f.id, f])), [flags.data]);

  return (
    <section aria-label="Flags" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-ink tracking-tight">Flags</h2>
          <p className="text-xs text-muted">
            Shared with the Telegram bot. Resolving or commenting here messages the site's RTOs; their replies show up here.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor="rto-name" className="text-xs text-muted">Posting as</label>
          <input
            id="rto-name"
            value={name}
            onChange={(e) => saveName(e.target.value)}
            maxLength={80}
            placeholder="Your name"
            className="text-sm rounded-lg border border-line bg-panel px-2 py-1 w-40 focus:outline-none focus:border-accent"
          />
          <button type="button" onClick={load} title="Reload flags"
            className="p-1.5 rounded-lg bg-panel hover:bg-line border border-line text-ink">
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {flags.error && <ErrorBox error={flags.error} />}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-4 space-y-3">
          <div className="flex gap-1 p-1 rounded-lg bg-canvas border border-line text-sm w-fit">
            {[['open', `Open (${open.length})`], ['resolved', `Resolved (${resolved.length})`]].map(([id, label]) => (
              <button key={id} type="button" onClick={() => { setView(id); setSelectedId(null); }}
                className={`px-3 py-1 rounded-md font-medium ${view === id ? 'bg-accent text-white' : 'text-muted hover:text-ink'}`}>
                {label}
              </button>
            ))}
          </div>
          {flags.loading && <p className="text-xs text-muted">Loading flags…</p>}
          {!flags.loading && shown.length === 0 && (
            <p className="text-sm text-muted">{view === 'open' ? 'No open flags.' : 'Nothing resolved yet.'}</p>
          )}
          <div className="space-y-2 max-h-[70vh] overflow-y-auto pr-1">
            {shown.map((f) => (
              <FlagRow key={f.id} flag={f} selected={selected?.id === f.id} onSelect={setSelectedId} />
            ))}
          </div>
        </div>

        <div className="lg:col-span-5">
          {selected ? (
            <FlagDetail siteId={siteId} flag={selected} name={name} onChanged={load} />
          ) : (
            <div className="bg-panel border border-line rounded-xl p-5 text-sm text-muted">Pick a flag to see its conversation.</div>
          )}
        </div>

        <aside className="lg:col-span-3 bg-panel border border-line rounded-xl p-4 space-y-3 h-fit">
          <h3 className="text-xs font-bold uppercase tracking-wide text-muted">Recent activity</h3>
          {activity.length === 0 && <p className="text-xs text-muted">Nothing yet. Updates from Telegram appear here.</p>}
          <ol className="space-y-3">
            {activity.map((u) => {
              const a = ACTION[u.action] || ACTION.comment;
              return (
                <li key={u.id}>
                  <button type="button" onClick={() => { const f = byId[u.flag_id]; if (f) { setView(f.resolved ? 'resolved' : 'open'); setSelectedId(f.id); } }}
                    className="text-left w-full text-xs hover:bg-canvas rounded p-1 -m-1">
                    <span className="font-semibold text-ink">{u.author_name}</span>{' '}
                    <span className={a.cls}>{a.text}</span>{' '}
                    <span className="font-mono text-ink">#{u.flag_id}</span>
                    {u.note && <span className="block text-muted italic truncate">“{u.note}”</span>}
                    <span className="flex items-center gap-2 mt-0.5"><SourceBadge source={u.source} /><span className="text-muted">{when(u.created_at)}</span></span>
                  </button>
                </li>
              );
            })}
          </ol>
        </aside>
      </div>
    </section>
  );
}

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Upload, Trash2, RefreshCw, Play, Square, ImageOff, CheckCircle2, AlertTriangle, Info } from 'lucide-react';
import { api, showTimestamp } from '../api';
import ErrorBox from './ErrorBox';

const SOURCE_TEXT = {
  UPLOADED: 'Uploaded photo',
  FOOTAGE: 'First usable video frame',
  NONE: 'No starting photo yet',
};

// Rebuild state in plain words
const STATE_TEXT = { IDLE: 'Not running', RUNNING: 'Running', SUCCEEDED: 'Done', FAILED: 'Failed', CANCELLED: 'Cancelled' };

const STATE_STYLE = {
  IDLE: 'bg-lavender/30 text-accent-ink border-lavender',
  RUNNING: 'bg-accent/10 text-accent border-accent/40',
  SUCCEEDED: 'bg-positive/10 text-positive border-positive/40',
  FAILED: 'bg-critical/10 text-critical border-critical/40',
  CANCELLED: 'bg-warn/10 text-warn border-warn/40',
};

function Chip({ children, className = '' }) {
  return (
    <span className={`text-xs font-bold px-2.5 py-1 rounded-full border ${className}`}>
      {children}
    </span>
  );
}

function BaselineCard({ info, locked, onChanged }) {
  const fileInput = useRef(null);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [anchor, setAnchor] = useState(info.anchor_percent != null ? String(info.anchor_percent) : '0');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => () => preview && URL.revokeObjectURL(preview), [preview]);

  const pick = (e) => {
    const chosen = e.target.files[0];
    setError(null);
    if (!chosen) return;
    setFile(chosen);
    setPreview(URL.createObjectURL(chosen));
  };

  const clearPick = () => {
    setFile(null);
    setPreview(null);
    if (fileInput.current) fileInput.current.value = '';
  };

  const anchorValue = Number(anchor);
  const anchorValid = anchor !== '' && Number.isFinite(anchorValue) && anchorValue >= 0 && anchorValue <= 100;

  const upload = async () => {
    setBusy(true);
    setError(null);
    try {
      await api(
        `/api/baselines/${info.camera_id}?anchor_percent=${anchorValue}&filename=${encodeURIComponent(file.name)}`,
        { method: 'POST', headers: { 'Content-Type': file.type || 'application/octet-stream' }, body: file },
      );
      clearPick();
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/baselines/${info.camera_id}`, { method: 'DELETE' });
      onChanged();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const shown = preview || info.image_url;

  return (
    <article className="bg-panel rounded-[20px] overflow-hidden flex flex-col" aria-label={`${info.camera_label} starting photo`}>
      <div className="px-5 pt-4 pb-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-bold text-ink">{info.camera_label}</span>
        <div className="flex items-center gap-2">
          {preview && <Chip className="bg-warn/10 text-warn-ink border-warn/40">Preview, not uploaded yet</Chip>}
          {info.rebuild_needed && !preview && <Chip className="bg-warn/10 text-warn-ink border-warn/40">Rebuild needed</Chip>}
          <Chip className="bg-lavender/30 text-accent-ink border-lavender">{SOURCE_TEXT[info.source]}</Chip>
        </div>
      </div>

      <div className="relative mx-4 aspect-video rounded-2xl overflow-hidden bg-ink flex items-center justify-center">
        {shown ? (
          <img src={shown} alt={`${info.camera_label} baseline`} className="w-full h-full object-contain" />
        ) : (
          <div className="text-center text-muted p-6">
            <ImageOff className="w-8 h-8 mx-auto mb-2" />
            <p className="text-xs">No starting photo yet. Upload one, or rebuild to use the first usable frame of the video.</p>
          </div>
        )}
      </div>

      <div className="px-5 py-4 space-y-3 text-sm">
        {info.source !== 'NONE' && !preview && (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5">
            <dt className="text-muted">Counts as</dt>
            <dd className="font-bold">{info.anchor_percent}% cleared</dd>
            <dt className="text-muted">{info.source === 'UPLOADED' ? 'Uploaded' : 'Photo taken'}</dt>
            <dd className="text-ink">{showTimestamp(info.taken_at)}</dd>
            {info.week != null && (
              <>
                <dt className="text-muted">Week</dt>
                <dd className="text-ink">Week {info.week}</dd>
              </>
            )}
            {info.original_name && (
              <>
                <dt className="text-muted">File</dt>
                <dd className="text-ink truncate" title={info.original_name}>{info.original_name}</dd>
              </>
            )}
            {info.width && (
              <>
                <dt className="text-muted">Size</dt>
                <dd className="text-ink">{info.width} × {info.height}</dd>
              </>
            )}
          </dl>
        )}

        <div className="space-y-2 border-t border-line pt-3">
          <label className="block text-sm font-bold text-accent" htmlFor={`file-${info.camera_id}`}>
            Use a different starting photo
          </label>
          <input
            id={`file-${info.camera_id}`}
            ref={fileInput}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={pick}
            disabled={locked || busy}
            className="block w-full text-xs file:mr-3 file:px-4 file:py-2 file:rounded-full file:border file:border-line file:bg-panel file:font-semibold file:text-ink hover:file:bg-canvas disabled:opacity-50"
          />
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-xs text-muted mb-1" htmlFor={`anchor-${info.camera_id}`}>
                Already cleared in this photo (%)
              </label>
              <input
                id={`anchor-${info.camera_id}`}
                type="number"
                min="0"
                max="100"
                step="1"
                value={anchor}
                onChange={(e) => setAnchor(e.target.value)}
                disabled={locked || busy}
                className="w-28 bg-panel border border-line rounded-full px-4 py-2 text-sm font-bold focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-50"
              />
            </div>
            <button
              onClick={upload}
              disabled={!file || !anchorValid || locked || busy}
              className="flex items-center gap-1.5 px-4 py-2 rounded-full bg-ink text-white font-semibold hover:opacity-90 transition disabled:opacity-40"
            >
              <Upload className="w-3.5 h-3.5" /> {busy ? 'Working…' : 'Upload'}
            </button>
            {file && (
              <button onClick={clearPick} disabled={busy} className="px-4 py-2 rounded-full border border-line bg-panel font-semibold hover:bg-canvas transition">
                Discard
              </button>
            )}
            {info.source === 'UPLOADED' && !file && (
              <button
                onClick={remove}
                disabled={locked || busy}
                className="flex items-center gap-1.5 px-4 py-2 rounded-full border border-line bg-panel font-semibold hover:bg-canvas transition disabled:opacity-40"
                title="Go back to the first usable frame of the video"
              >
                <Trash2 className="w-3.5 h-3.5" /> Remove upload
              </button>
            )}
          </div>
          {!anchorValid && <p className="text-critical">Enter a number from 0 to 100.</p>}
          {error && <ErrorBox title="Could not change the starting photo" error={error} />}
        </div>
      </div>
    </article>
  );
}

function RebuildPanel({ status, anyRebuildNeeded, siteId, currentZone, onStart, onCancel, starting, error }) {
  const [confirming, setConfirming] = useState(false);
  const [trial, setTrial] = useState('');
  const [scope, setScope] = useState('current');
  const running = status && status.state === 'RUNNING';
  const total = status ? status.total_weeks : 0;
  const done = status ? status.weeks_done : 0;
  const percent = total > 0 ? Math.round((100 * done) / total) : 0;
  const trialWeeks = trial === '' ? null : Number(trial);
  const trialValid = trialWeeks === null || (Number.isInteger(trialWeeks) && trialWeeks >= 1);
  const siteName = currentZone?.shortName || currentZone?.name || siteId;

  return (
    <section aria-label="Rebuild" className="bg-panel rounded-[20px] p-[22px] space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-extrabold text-ink">Re-measure every week</h2>
          <p className="text-sm text-muted">Rebuilds the timeline against the starting photos.</p>
          <p className="mt-2 text-xs text-muted max-w-2xl">
            Each week sends several images to Gemini, so a full rebuild takes a while and uses model quota. The current
            timeline stays visible while it runs and is replaced only when every week is done; the previous one is kept as a
            backup.
          </p>
        </div>
        {status && <Chip className={STATE_STYLE[status.state]}>{STATE_TEXT[status.state] || status.state}</Chip>}
      </div>

      {anyRebuildNeeded && !running && (
        <p role="status" className="flex items-center gap-2 text-xs text-warn">
          <AlertTriangle className="w-4 h-4 shrink-0" /> The stored weeks were not measured against the starting photos shown here.
          Rebuild to apply them.
        </p>
      )}

      {!running && !confirming && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-4 text-xs font-medium">
            <span className="text-muted text-xs">What to rebuild:</span>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="radio"
                name="rebuildScope"
                value="current"
                checked={scope === 'current'}
                onChange={() => setScope('current')}
                className="text-accent focus:ring-accent"
              />
              <span className="text-ink">Current site ({siteName})</span>
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="radio"
                name="rebuildScope"
                value="all"
                checked={scope === 'all'}
                onChange={() => setScope('all')}
                className="text-accent focus:ring-accent"
              />
              <span className="text-ink">All sites</span>
            </label>
          </div>

          <div className="flex flex-wrap items-end gap-3 pt-1">
            <button
              onClick={() => setConfirming(true)}
              disabled={starting}
              className="flex items-center gap-1.5 px-5 py-2.5 rounded-full bg-ink text-white text-sm font-semibold hover:opacity-90 transition disabled:opacity-40"
            >
              <Play className="w-4 h-4" /> Rebuild {scope === 'all' ? 'all sites' : siteName}
            </button>
            <div>
              <label className="block text-xs text-muted mb-1" htmlFor="trial-weeks">Try it on the first few weeks only (optional)</label>
              <input
                id="trial-weeks"
                type="number"
                min="1"
                step="1"
                placeholder="all"
                value={trial}
                onChange={(e) => setTrial(e.target.value)}
                className="w-28 bg-panel border border-line rounded-full px-4 py-2 text-sm font-bold focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>
            {!trialValid && <p className="text-xs text-critical">Enter a whole number of 1 or more.</p>}
          </div>
        </div>
      )}

      {!running && confirming && (
        <div role="alertdialog" aria-label="Confirm rebuild" className="rounded-2xl border border-warn/40 bg-warn/10 p-4 text-sm space-y-3">
          <p className="text-ink">
            {trialWeeks ? `Measure the first ${trialWeeks} weeks of ` : 'Measure every week of '}
            <strong>{scope === 'all' ? 'all sites' : siteName}</strong> again and replace the current timeline?
            {trialWeeks ? ' Weeks after that will be missing, and the dashboard will say the timeline is incomplete.' : ''}
          </p>
          <div className="flex gap-2">
            <button
              onClick={() => {
                setConfirming(false);
                onStart(trialWeeks, scope === 'all' ? 'all' : siteId);
              }}
              disabled={!trialValid}
              className="px-4 py-2 rounded-full bg-ink text-white font-semibold hover:opacity-90 transition disabled:opacity-40"
            >
              Yes, rebuild
            </button>
            <button onClick={() => setConfirming(false)} className="px-4 py-2 rounded-full border border-line bg-panel font-semibold hover:bg-canvas transition">
              Cancel
            </button>
          </div>
        </div>
      )}

      {error && <ErrorBox title="Rebuild" error={error} />}

      {status && status.state !== 'IDLE' && (
        <div className="space-y-3">
          <div>
            <div className="flex justify-between text-xs mb-1">
              <span>
                {status.state === 'RUNNING' && total === 0 ? 'Starting (reading the footage)…' : `${done} of ${total} weeks`}
              </span>
              <span>{percent}%</span>
            </div>
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={percent}
              aria-label="Rebuild progress"
              className="h-2 rounded-full bg-canvas border border-line overflow-hidden"
            >
              <div className="h-full bg-accent transition-all duration-500" style={{ width: `${percent}%` }} />
            </div>
          </div>

          {running && (
            <button
              onClick={onCancel}
              className="flex items-center gap-1.5 px-4 py-2 rounded-full border border-line bg-panel hover:bg-canvas text-xs font-semibold transition"
            >
              <Square className="w-3.5 h-3.5" /> Cancel rebuild
            </button>
          )}

          {status.state === 'SUCCEEDED' && (
            <p className="flex items-center gap-2 text-xs text-positive">
              <CheckCircle2 className="w-4 h-4" /> The new timeline is live. The previous one was kept as a backup.
            </p>
          )}
          {status.state === 'CANCELLED' && (
            <p className="text-xs text-warn">Cancelled. The timeline was left as it was.</p>
          )}
          {status.state === 'FAILED' && (
            <div role="alert" className="rounded-xl bg-critical/10 border border-critical/40 p-3 text-xs text-critical whitespace-pre-wrap break-words">
              {status.error}
              <p className="mt-1 font-sans">The timeline was left as it was.</p>
            </div>
          )}

          {status.recent.length > 0 && (
            <div>
              <p className="text-xs font-bold text-accent-ink mb-1">Latest weeks</p>
              <ul className="text-xs divide-y divide-line border border-line rounded-2xl">
                {status.recent.map((w) => (
                  <li key={w.week} className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5">
                    <span>W{w.week} {w.date}</span>
                    <span className="flex items-center gap-2">
                      <span className="font-bold">{w.clearance_percent}%</span>
                      <span className="text-muted">{{ CONCURRENT_AGREEMENT: 'cameras agree', DISPUTE: 'cameras disagree', SINGLE_SOURCE: '1 camera' }[w.verdict] || w.verdict.replace('_', ' ')}</span>
                      {w.revised_after_discussion && <Chip className="bg-accent/10 text-accent border-accent/40">cameras re-checked</Chip>}
                      {w.drops > 0 && <Chip className="bg-critical/10 text-critical border-critical/40">{w.drops} drop{w.drops > 1 ? 's' : ''}</Chip>}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export default function BaselinePage({ siteId = 'civil', currentZone, onRebuilt }) {
  const [baselines, setBaselines] = useState({ data: null, error: null, loading: true });
  const [status, setStatus] = useState(null);
  const [rebuildError, setRebuildError] = useState(null);
  const [starting, setStarting] = useState(false);
  const previousState = useRef(null);

  const loadBaselines = useCallback(async () => {
    try {
      const q = siteId ? `?zone=${encodeURIComponent(siteId)}` : '';
      const data = await api(`/api/baselines${q}`);
      setBaselines({ data, error: null, loading: false });
    } catch (error) {
      setBaselines({ data: null, error, loading: false });
    }
  }, [siteId]);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await api('/api/rebuild'));
    } catch (error) {
      setRebuildError(error);
    }
  }, []);

  useEffect(() => {
    loadBaselines();
    loadStatus();
  }, [loadBaselines, loadStatus]);

  const running = status && status.state === 'RUNNING';

  // Poll while a rebuild runs, including one that was started before this page opened
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(loadStatus, 2000);
    return () => clearInterval(timer);
  }, [running, loadStatus]);

  // When a rebuild finishes, show the new baselines and let the rest of the app reload its data
  useEffect(() => {
    const now = status ? status.state : null;
    if (previousState.current === 'RUNNING' && now === 'SUCCEEDED') {
      loadBaselines();
      if (onRebuilt) onRebuilt();
    }
    previousState.current = now;
  }, [status, loadBaselines, onRebuilt]);

  const start = async (weeks, targetZone = siteId) => {
    setStarting(true);
    setRebuildError(null);
    try {
      const params = new URLSearchParams();
      if (targetZone) params.set('zone', targetZone);
      if (weeks) params.set('weeks', String(weeks));
      setStatus(await api(`/api/rebuild?${params.toString()}`, { method: 'POST' }));
    } catch (error) {
      setRebuildError(error);
    } finally {
      setStarting(false);
    }
  };

  const cancel = async () => {
    setRebuildError(null);
    try {
      setStatus(await api('/api/rebuild/cancel', { method: 'POST' }));
    } catch (error) {
      setRebuildError(error);
      loadStatus();
    }
  };

  const data = baselines.data;
  const anyRebuildNeeded = !!data && (!!data.timeline_error || data.cameras.some((c) => c.rebuild_needed));

  const siteTitle = currentZone ? `${currentZone.name} baselines` : 'Baselines';

  return (
    <div className="space-y-4">
      {/* What a baseline is, in plain words */}
      <section aria-label="About baselines" className="bg-panel rounded-[20px] p-[22px]">
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
          <h2 className="text-sm font-bold text-accent">{siteTitle}</h2>
          {currentZone?.note && <p className="rounded-full bg-lavender/30 px-3 py-1 text-xs font-semibold text-accent-ink">{currentZone.note}</p>}
        </div>
        <p className="mt-1.5 text-lg font-bold text-ink">A baseline is the starting photo that every % is measured from.</p>

        <p className="mt-2 text-sm leading-relaxed text-muted max-w-4xl">
          Each camera&apos;s baseline counts as <b className="font-bold text-accent">0%</b>. Fully cleared or demolished counts as{' '}
          <b className="font-bold text-positive-ink">100%</b>.
        </p>
        <p className="mt-1 text-sm leading-relaxed text-muted max-w-4xl">
          If a baseline photo is <b className="font-bold text-warn-ink">blocked, blurry or too dark</b>, upload an image below to use a different starting view
          instead.
        </p>
        {!currentZone && (
          <p className="mt-2 text-xs text-muted">
            If the new photo already shows cleared ground, enter how much, so later weeks start from that figure. After changing a baseline, rebuild the timeline.
          </p>
        )}
      </section>

      {baselines.loading && (
        <div role="status" className="bg-panel rounded-[20px] p-6 text-sm text-muted">Loading starting photos…</div>
      )}
      {baselines.error && <ErrorBox title="Baselines unavailable" error={baselines.error} />}

      {data && data.timeline_error && (
        <div role="status" className="flex items-start gap-2 bg-warn/10 border border-warn/40 rounded-[20px] p-4 text-xs">
          <Info className="w-4 h-4 text-warn shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold text-ink">The stored timeline needs a rebuild.</p>
            <p className="text-muted mt-1 whitespace-pre-wrap break-words">{data.timeline_error}</p>
          </div>
        </div>
      )}

      {/* Starting photos on the left, re-measuring on the right */}
      <div className="grid grid-cols-12 gap-4 items-start">
        <div className="col-span-12 xl:col-span-7 space-y-4">
          {data &&
            data.cameras.map((c) => (
              <BaselineCard
                key={`${c.camera_id}-${c.image_url}-${c.anchor_percent}`}
                info={c}
                locked={!!running}
                onChanged={loadBaselines}
              />
            ))}
          {running && <p className="text-xs text-muted">Uploads are locked while a rebuild is running.</p>}
        </div>
        <div className="col-span-12 xl:col-span-5">
          <RebuildPanel
            status={status}
            anyRebuildNeeded={anyRebuildNeeded}
            siteId={siteId}
            currentZone={currentZone}
            onStart={start}
            onCancel={cancel}
            starting={starting}
            error={rebuildError}
          />
        </div>
      </div>
    </div>
  );
}

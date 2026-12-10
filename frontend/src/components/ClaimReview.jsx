import React, { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, FileCheck2, HelpCircle, AlertTriangle } from 'lucide-react';
import { FOCUS } from './ZoneCard';
import { api } from '../api';
import { formatSgd } from '../paymentModel';

// The Lead RTO's decision on a month's claim: recommended for certification, or questioned with a reason.
// Made here or in the Telegram bot (/finance); both write claim_reviews and the other Lead RTOs are told.
// The RTO recommends; a QS certifies. Nothing here releases money.

const NAME_KEY = 'rtoName'; // shared with the Flags page ("Posting as")

function readName() {
  try {
    return localStorage.getItem(NAME_KEY) || '';
  } catch {
    return '';
  }
}

function saveName(v) {
  try {
    localStorage.setItem(NAME_KEY, v);
  } catch {
    /* private window: the name is just not remembered */
  }
}

function shortDate(iso) {
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

const BASIS_WORD = { site: 'your site figure', camera: "camera's figure" };

function Status({ review, changed, corrected }) {
  if (!review) return <p className="text-xs text-muted">Not reviewed by the Lead RTO yet</p>;
  const ok = review.decision === 'recommended';
  const Icon = ok ? CheckCircle2 : HelpCircle;
  return (
    <div className="space-y-1">
      <p className={`flex items-center gap-1.5 text-sm font-semibold ${ok ? 'text-accent' : 'text-warn-ink'}`}>
        <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
        {ok ? 'Recommended' : 'Questioned'} by {review.source === 'telegram' ? 'Lead RTO' : review.actor_name}
        <span className="font-normal text-muted">
          ({review.source === 'telegram' ? 'Telegram' : 'dashboard'}, {shortDate(review.created_at)}, {formatSgd(review.amount_sgd)}
          {corrected ? ` on ${BASIS_WORD[review.basis] || BASIS_WORD.site}` : ''})
        </span>
      </p>
      {review.reason && <p className="text-xs text-muted pl-5">“{review.reason}”</p>}
      {changed && (
        <p className="flex items-center gap-1.5 text-xs text-warn-ink pl-5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          New scans changed the claim since then.
        </p>
      )}
    </div>
  );
}

export default function ClaimReview({ siteId, month, basis = 'site', amount = null, corrected = false, onLoaded }) {
  const [claim, setClaim] = useState({ data: null, error: null });
  const [form, setForm] = useState(null); // null | 'recommended' | 'questioned'
  const [name, setName] = useState(readName);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const onLoadedRef = useRef(onLoaded);
  onLoadedRef.current = onLoaded;

  const load = useCallback(async () => {
    if (!siteId || !month) return;
    try {
      const data = await api(`/api/sites/${siteId}/claim?month=${month}`);
      setClaim({ data, error: null });
      onLoadedRef.current?.(data);
    } catch (error) {
      setClaim({ data: null, error });
    }
  }, [siteId, month]);

  useEffect(() => {
    setForm(null);
    setMsg(null);
    load();
    const t = setInterval(load, 15000); // picks up a decision made in the Telegram bot
    return () => clearInterval(t);
  }, [load]);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      saveName(name.trim());
      const out = await api(`/api/sites/${siteId}/claim/${month}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ author: name.trim(), decision: form, reason: reason.trim() || null, basis }),
      });
      setClaim({ data: out.claim, error: null });
      onLoadedRef.current?.(out.claim);
      setForm(null);
      setReason('');
      setMsg(`Saved. ${out.notified} Lead RTO${out.notified === 1 ? '' : 's'} told on Telegram.`);
    } catch (error) {
      setMsg(error.message);
    } finally {
      setBusy(false);
    }
  };

  const c = claim.data;
  // The decision already in place for these figures (a decision on the other figures can be replaced)
  const current = c?.review && !c.changed_since_review && (c.review.basis || 'site') === basis ? c.review.decision : null;
  const shown = formatSgd(amount ?? c?.total_sgd ?? 0);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {claim.error ? (
          <p className="text-xs text-warn-ink">Review status unavailable: {claim.error.message}</p>
        ) : (
          <Status review={c?.review} changed={c?.changed_since_review} corrected={corrected} />
        )}
        {!form && (
          <div className="flex items-center gap-2">
            {current !== 'questioned' && (
              <button
                type="button"
                disabled={!c}
                onClick={() => setForm('questioned')}
                className={`flex items-center gap-1.5 rounded-full border border-line bg-panel px-4 py-2 text-sm font-semibold hover:bg-canvas transition disabled:opacity-50 ${FOCUS}`}
              >
                <HelpCircle className="w-4 h-4" aria-hidden="true" /> Question
              </button>
            )}
            {current !== 'recommended' && (
              <button
                type="button"
                disabled={!c}
                onClick={() => setForm('recommended')}
                className={`flex items-center gap-1.5 rounded-full bg-ink px-4 py-2 text-sm font-semibold text-white hover:opacity-90 transition disabled:opacity-50 ${FOCUS}`}
              >
                <FileCheck2 className="w-4 h-4" aria-hidden="true" /> Recommend for certification
              </button>
            )}
          </div>
        )}
      </div>

      {form && c && (
        <form onSubmit={submit} className="rounded-2xl bg-canvas p-4 space-y-3">
          <p className="text-sm font-semibold">
            {form === 'recommended' ? `Recommend ${shown} for certification?` : `What is wrong with the ${shown} claim?`}
            {corrected && <span className="font-normal text-muted"> (on {BASIS_WORD[basis]})</span>}
          </p>
          <div className="flex flex-wrap gap-3">
            <label className="flex flex-col gap-1 text-xs text-muted">
              Your name
              <input
                required
                maxLength={80}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className={`rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink ${FOCUS}`}
              />
            </label>
            <label className="flex flex-1 min-w-[220px] flex-col gap-1 text-xs text-muted">
              {form === 'recommended' ? 'Note (optional)' : 'Reason'}
              <input
                required={form === 'questioned'}
                maxLength={500}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder={form === 'questioned' ? 'e.g. slab not poured yet in the east bay' : ''}
                className={`rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink ${FOCUS}`}
              />
            </label>
          </div>
          <p className="text-xs text-muted">The Lead RTOs are told on Telegram. A QS certifies; nothing here releases money.</p>
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={busy}
              className={`rounded-full bg-ink px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50 ${FOCUS}`}
            >
              {busy ? 'Saving…' : form === 'recommended' ? 'Recommend' : 'Send question'}
            </button>
            <button
              type="button"
              onClick={() => setForm(null)}
              className={`rounded-full border border-line px-4 py-2 text-sm font-semibold hover:bg-panel ${FOCUS}`}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      {msg && <p className="text-xs text-muted" role="status">{msg}</p>}
    </div>
  );
}

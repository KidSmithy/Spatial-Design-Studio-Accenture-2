import React, { useEffect, useRef, useState } from 'react';
import { MessageSquareText, Send, Loader2, AlertTriangle, CalendarDays, Bot } from 'lucide-react';
import CameraFindings from './CameraFindings';
import CameraOfflinePlaceholder from './CameraOfflinePlaceholder';

// Suggestions tailored for demolition and site clearing operations
const SUGGESTIONS = [
  'Inspect excavator activity and debris removal',
  'How many workers and heavy machines are active?',
  'Which sections of the building structure have been torn down?',
  'Is rubble or concrete being loaded onto haul trucks?',
];

function Reply({ result, query }) {
  const active = [...result.cameras.filter((c) => c.status === 'ACTIVE')].sort((a, b) => {
    const aBase = Boolean(a.is_baseline || a.camera_id?.endsWith('_baseline'));
    const bBase = Boolean(b.is_baseline || b.camera_id?.endsWith('_baseline'));
    if (aBase !== bBase) return aBase ? -1 : 1;
    return 0;
  });
  const missing = result.cameras.filter((c) => c.status !== 'ACTIVE');
  return (
    <div className="space-y-4 w-full">
      <p className="text-sm text-ink">
        Here is what the vision agents found on <span className="font-mono font-semibold">{result.date}</span> for{' '}
        <em>“{query}”</em>.
      </p>

      <div className="bg-canvas border border-line rounded-lg p-3 text-xs font-mono flex flex-wrap items-center justify-between gap-3">
        <div className="max-w-3xl">
          <span className="px-2 py-0.5 rounded bg-accent/10 text-accent border border-accent/40 font-bold">{result.verdict}</span>
          <p className="text-[11px] text-muted mt-1 font-sans">{result.arbiter_reasoning}</p>
        </div>
        <div className="text-right text-ink">
          Mean <span className="text-accent font-bold">{result.clearance_percent}%</span> • range {result.clearance_min_pct}–
          {result.clearance_max_pct}% • spread {result.spread_pct}%
        </div>
      </div>

      {missing.map((c) => (
        <div key={c.camera_id} className="space-y-1.5">
          <p className="text-xs text-warn font-mono">
            {c.camera_label}: no footage. {c.exclusion_detail}
          </p>
          <div className="max-w-xl aspect-video rounded-xl overflow-hidden border border-line">
            <CameraOfflinePlaceholder
              cameraLabel={c.camera_label}
              date={result.date}
              detail={c.exclusion_detail}
            />
          </div>
        </div>
      ))}

      {active.map((c) => (
        <div key={c.camera_id} className="space-y-1.5">
          {!c.included && (
            <p className="text-xs text-warn font-mono">
              {c.camera_label} is left out of the clearance average{c.exclusion_detail ? `: ${c.exclusion_detail}` : '.'}
            </p>
          )}
          <CameraFindings cam={c} />
        </div>
      ))}
    </div>
  );
}

export default function InspectionChat({ selectedDate, onInvestigate }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const lastRef = useRef(null);

  useEffect(() => {
    lastRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [messages.length]);

  const send = async (text, date, { retry = false } = {}) => {
    const query = text.trim();
    if (!query || !date || sending) return;
    // A retry replaces the failed attempt instead of repeating the question
    setMessages((prev) => (retry ? prev.filter((m) => !(m.role === 'error' && m.query === query && m.date === date)) : [...prev, { role: 'user', text: query, date }]));
    setInput('');
    setSending(true);
    try {
      const result = await onInvestigate(date, query);
      setMessages((prev) => [...prev, { role: 'assistant', result, query }]);
    } catch (error) {
      setMessages((prev) => [...prev, { role: 'error', text: error.message, query, date }]);
    } finally {
      setSending(false);
    }
  };

  return (
    <section aria-label="Inspection query" className="bg-panel border border-line rounded-xl p-5 space-y-4 shadow-sm">
      <div className="border-b border-line pb-4">
        <h2 className="text-base font-semibold text-ink flex items-center gap-2">
          <MessageSquareText className="w-4 h-4 text-accent" />
          Inspection query
        </h2>
        <p className="text-xs text-muted">
          Ask the AI about the footage for the date chosen above. It cuts a clip from each camera and the vision agents answer
          your question about it. Your question shapes the machinery and activity findings; the clearance figures do not
          depend on it. A date that has not been analysed before takes a minute or more.
        </p>
      </div>

      <div className="space-y-5" aria-live="polite">
        {messages.length === 0 && !sending && (
          <div className="space-y-3">
            <p className="text-sm text-muted flex items-center gap-2">
              <Bot className="w-4 h-4 text-accent" /> What would you like to check in this day's footage?
            </p>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => send(s, selectedDate)}
                  disabled={!selectedDate}
                  className="text-xs px-3 py-1.5 rounded-full border border-line bg-canvas hover:border-accent hover:text-accent transition text-left disabled:opacity-50"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} ref={i === messages.length - 1 ? lastRef : null} className="scroll-mt-24">
            {m.role === 'user' && (
              <div className="flex justify-end">
                <div className="max-w-[80%] px-4 py-2.5 rounded-2xl rounded-br-md bg-accent text-white text-sm">
                  {m.text}
                  <span className="flex items-center gap-1 text-[10px] font-mono text-white/80 mt-1">
                    <CalendarDays className="w-3 h-3" /> {m.date}
                  </span>
                </div>
              </div>
            )}
            {m.role === 'assistant' && <Reply result={m.result} query={m.query} />}
            {m.role === 'error' && (
              <div role="alert" className="max-w-2xl px-4 py-3 rounded-2xl rounded-bl-md bg-critical/10 border border-critical/40 text-sm">
                <p className="flex items-center gap-1.5 font-medium text-critical">
                  <AlertTriangle className="w-4 h-4" /> Could not analyse {m.date}
                </p>
                <p className="text-xs mt-1 break-words">{m.text}</p>
                <button
                  onClick={() => send(m.query, m.date, { retry: true })}
                  disabled={sending}
                  className="mt-2 text-xs px-2.5 py-1 rounded-md bg-critical text-white disabled:opacity-50"
                >
                  Try again
                </button>
              </div>
            )}
          </div>
        ))}

        {sending && (
          <div role="status" className="flex items-center gap-2 text-sm text-muted font-mono">
            <Loader2 className="w-4 h-4 animate-spin text-accent" />
            Cutting clips and asking the vision agents… this can take a minute or more.
          </div>
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(input, selectedDate);
        }}
        className="space-y-2 pt-1"
      >
        <p className="text-[11px] text-muted font-mono flex items-center gap-1.5">
          <CalendarDays className="w-3.5 h-3.5 text-accent" />
          {selectedDate ? `Asking about ${selectedDate}. Change the date in Site Change Analysis above.` : 'Pick a date in Site Change Analysis above first.'}
        </p>
        <div className="flex gap-2">
          <label htmlFor="inspection-input" className="sr-only">
            Your question about this day's footage
          </label>
          <input
            id="inspection-input"
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            maxLength={500}
            disabled={sending}
            placeholder="Ask about the footage, for example: are any excavators working near the trees?"
            className="flex-1 bg-canvas border border-line rounded-lg px-3 py-2.5 text-sm text-ink focus:outline-none focus:border-accent shadow-inner disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={sending || !selectedDate || !input.trim()}
            className="bg-accent hover:bg-accent/90 text-white font-medium px-4 py-2 rounded-lg text-sm transition flex items-center gap-1.5 shadow-md shadow-accent/20 disabled:opacity-50 min-w-[110px] justify-center"
          >
            <Send className="w-4 h-4" />
            <span>Ask</span>
          </button>
        </div>
      </form>
    </section>
  );
}

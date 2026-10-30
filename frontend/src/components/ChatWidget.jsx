import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MessageCircle, X, Send, Bot, Loader2, RotateCcw, AlertTriangle } from 'lucide-react';
import { api, showTimestamp } from '../api';

const SUGGESTIONS = [
  'How is the project going overall?',
  'Which weeks had a dispute between the cameras?',
  'When did clearance drop the most?',
  'Show me footage from week 26',
];

const newSessionId = () =>
  typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : `s-${Date.now()}-${Math.random().toString(36).slice(2)}`;

// The assistant replies in light markdown (bold and bullet lists). Rendered as React elements, never as HTML.
function Inline({ text }) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : <React.Fragment key={i}>{part}</React.Fragment>,
  );
}

function Markdown({ text }) {
  const blocks = [];
  let list = null;
  text.split('\n').forEach((line, i) => {
    const heading = line.match(/^\s*#{1,4}\s+(.*)$/);
    if (heading) {
      list = null;
      blocks.push({ type: 'h', text: heading[1], key: i });
      return;
    }
    const bullet = line.match(/^\s*[-*]\s+(.*)$/);
    if (bullet) {
      if (!list) {
        list = [];
        blocks.push({ type: 'ul', items: list, key: i });
      }
      list.push(bullet[1]);
    } else {
      list = null;
      if (line.trim()) blocks.push({ type: 'p', text: line, key: i });
    }
  });
  return (
    <div className="space-y-1.5">
      {blocks.map((b) =>
        b.type === 'h' ? (
          <p key={b.key} className="font-semibold pt-1">
            <Inline text={b.text} />
          </p>
        ) : b.type === 'ul' ? (
          <ul key={b.key} className="list-disc pl-4 space-y-0.5">
            {b.items.map((item, j) => (
              <li key={j}>
                <Inline text={item} />
              </li>
            ))}
          </ul>
        ) : (
          <p key={b.key}>
            <Inline text={b.text} />
          </p>
        ),
      )}
    </div>
  );
}

function Attachment({ a }) {
  return (
    <figure className="mt-2 rounded-lg overflow-hidden border border-line bg-ink">
      {a.video_url ? (
        <video
          src={a.video_url}
          poster={a.frame_url}
          controls
          muted
          loop
          playsInline
          preload="metadata"
          aria-label={a.caption}
          className="w-full aspect-video object-cover"
        />
      ) : (
        <img src={a.frame_url} alt={a.caption} className="w-full aspect-video object-cover" />
      )}
      <figcaption className="px-2.5 py-1.5 bg-canvas text-[11px] text-muted font-mono">
        {a.caption} • {showTimestamp(a.timestamp)}
      </figcaption>
    </figure>
  );
}

export default function ChatWidget({ open, onOpenChange, pending, onPendingHandled }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const sessionId = useRef(newSessionId());
  const endRef = useRef(null);
  const inputRef = useRef(null);
  const handledPending = useRef(null);

  const send = useCallback(
    async (text) => {
      const question = text.trim();
      if (!question || sending) return;
      setMessages((prev) => [...prev, { role: 'user', text: question }]);
      setInput('');
      setSending(true);
      try {
        const result = await api('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: sessionId.current, message: question }),
        });
        setMessages((prev) => [...prev, { role: 'assistant', text: result.reply, attachments: result.attachments }]);
      } catch (error) {
        setMessages((prev) => [...prev, { role: 'error', text: error.message, retry: question }]);
      } finally {
        setSending(false);
      }
    },
    [sending],
  );

  // A question sent from elsewhere in the app (for example "Ask AI about this" on an event)
  useEffect(() => {
    if (pending && handledPending.current !== pending.id) {
      handledPending.current = pending.id;
      send(pending.text);
      onPendingHandled();
    }
  }, [pending, send, onPendingHandled]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' });
  }, [messages, sending, open]);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  const reset = () => {
    sessionId.current = newSessionId();
    setMessages([]);
  };

  if (!open) {
    return (
      <button
        onClick={() => onOpenChange(true)}
        className="fixed bottom-5 right-5 z-50 flex items-center gap-2 px-4 py-3 rounded-full bg-accent text-white shadow-lg shadow-accent/30 hover:opacity-90 transition"
      >
        <MessageCircle className="w-5 h-5" />
        <span className="text-sm font-medium">Ask AI</span>
      </button>
    );
  }

  return (
    <aside
      aria-label="Site assistant"
      onKeyDown={(e) => e.key === 'Escape' && onOpenChange(false)}
      className="fixed bottom-5 right-5 z-50 w-[400px] max-w-[calc(100vw-2rem)] h-[600px] max-h-[calc(100vh-2.5rem)] bg-panel border border-line rounded-2xl shadow-2xl flex flex-col overflow-hidden"
    >
      <header className="flex items-center justify-between px-4 py-3 border-b border-line bg-canvas">
        <div className="flex items-center gap-2">
          <Bot className="w-5 h-5 text-accent" />
          <div>
            <p className="text-sm font-semibold leading-tight">Site assistant</p>
            <p className="text-[10px] text-muted font-mono">Answers from the stored weekly readings</p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button onClick={reset} title="Start a new conversation" aria-label="New conversation" className="p-1.5 rounded-lg text-muted hover:text-ink hover:bg-line">
            <RotateCcw className="w-4 h-4" />
          </button>
          <button onClick={() => onOpenChange(false)} aria-label="Close assistant" className="p-1.5 rounded-lg text-muted hover:text-ink hover:bg-line">
            <X className="w-4 h-4" />
          </button>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto p-4 space-y-3" aria-live="polite">
        {messages.length === 0 && (
          <div className="space-y-3">
            <p className="text-sm text-muted">
              Ask about progress, camera disagreements, obstructed views or a specific week. I can also show footage.
            </p>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="text-xs px-3 py-1.5 rounded-full border border-line bg-canvas hover:border-accent hover:text-accent transition text-left"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} className={m.role === 'user' ? 'flex justify-end' : 'flex justify-start'}>
            {m.role === 'user' && (
              <div className="max-w-[85%] px-3.5 py-2 rounded-2xl rounded-br-md bg-accent text-white text-sm">{m.text}</div>
            )}
            {m.role === 'assistant' && (
              <div className="max-w-[92%] px-3.5 py-2.5 rounded-2xl rounded-bl-md bg-canvas border border-line text-sm">
                <Markdown text={m.text} />
                {m.attachments.map((a) => (
                  <Attachment key={`${a.kind}-${a.date}-${a.camera_id}`} a={a} />
                ))}
              </div>
            )}
            {m.role === 'error' && (
              <div role="alert" className="max-w-[92%] px-3.5 py-2.5 rounded-2xl rounded-bl-md bg-critical/10 border border-critical/40 text-sm">
                <p className="flex items-center gap-1.5 font-medium text-critical">
                  <AlertTriangle className="w-4 h-4" /> The assistant could not answer
                </p>
                <p className="text-xs mt-1 break-words">{m.text}</p>
                <button onClick={() => send(m.retry)} disabled={sending} className="mt-2 text-xs px-2.5 py-1 rounded-md bg-critical text-white disabled:opacity-50">
                  Try again
                </button>
              </div>
            )}
          </div>
        ))}

        {sending && (
          <div role="status" className="flex items-center gap-2 text-xs text-muted font-mono">
            <Loader2 className="w-4 h-4 animate-spin" /> Looking through the readings…
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
        className="flex items-center gap-2 p-3 border-t border-line bg-canvas"
      >
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          maxLength={2000}
          placeholder="Ask about the site…"
          aria-label="Message"
          className="flex-1 px-3 py-2 rounded-lg border border-line bg-panel text-sm focus:outline-none focus:border-accent"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          aria-label="Send"
          className="p-2.5 rounded-lg bg-accent text-white disabled:opacity-40 hover:opacity-90 transition"
        >
          <Send className="w-4 h-4" />
        </button>
      </form>
    </aside>
  );
}

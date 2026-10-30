import React from 'react';
import { MessageSquareText, Play, RotateCcw } from 'lucide-react';

// The question the AI vision analyst is asked about the frame. It only steers the machinery analysis;
// the clearance measurement does not depend on it. Running it analyses the date picked in the seeker.
export default function InspectionQuery({ selectedDate, queryText, onQueryChange, onRun, loading }) {
  return (
    <section aria-label="Inspection query" className="bg-panel border border-line rounded-xl p-5 space-y-3 shadow-sm">
      <div>
        <h2 className="text-base font-semibold text-ink flex items-center gap-2">
          <MessageSquareText className="w-4 h-4 text-accent" />
          Inspection query
        </h2>
        <p className="text-xs text-muted">
          What the AI should look for in the frames. It steers the machinery and activity findings. The clearance figures do not
          depend on it. Running it analyses the date chosen in Daily Footage above
          {selectedDate ? <span className="font-mono text-ink"> ({selectedDate})</span> : ''}.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          onRun();
        }}
        className="flex flex-col sm:flex-row gap-2"
      >
        <label htmlFor="inspection-query" className="sr-only">
          Inspection query
        </label>
        <input
          id="inspection-query"
          type="text"
          value={queryText}
          onChange={(e) => onQueryChange(e.target.value)}
          placeholder="For example: count workers and check tree protection"
          className="flex-1 bg-canvas border border-line rounded-lg px-3 py-2 text-sm text-ink focus:outline-none focus:border-accent shadow-inner"
        />
        <button
          type="submit"
          disabled={loading || !selectedDate || !queryText.trim()}
          className="bg-accent hover:bg-accent/90 text-white font-medium px-4 py-2 rounded-lg text-sm transition flex items-center gap-1.5 shadow-md shadow-accent/20 disabled:opacity-50 min-w-[170px] justify-center"
        >
          {loading ? (
            <>
              <RotateCcw className="w-4 h-4 animate-spin" />
              <span>Analysing…</span>
            </>
          ) : (
            <>
              <Play className="w-4 h-4" />
              <span>Run with this query</span>
            </>
          )}
        </button>
      </form>
    </section>
  );
}

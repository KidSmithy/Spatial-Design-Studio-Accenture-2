import React from 'react';
import { Layers, RefreshCw, Map } from 'lucide-react';

export default function Header({ backendReachable, onRefresh, refreshing, projectRange, zoneName, onBack, page, onPageChange }) {
  const status =
    backendReachable === null
      ? { text: 'Backend: CHECKING', dot: 'bg-concrete' }
      : backendReachable
        ? { text: 'Backend: CONNECTED', dot: 'bg-positive' }
        : { text: 'Backend: UNREACHABLE', dot: 'bg-critical' };

  return (
    <header className="border-b border-line bg-panel backdrop-blur px-6 py-4 flex flex-wrap items-center justify-between gap-4 sticky top-0 z-50">
      <div className="flex items-center space-x-3">
        <div className="p-2.5 bg-accent/10 border border-accent/40 rounded-xl text-accent shadow-lg shadow-accent/10">
          <Layers className="w-6 h-6" />
        </div>
        <div>
          <h1 className="text-xl font-bold tracking-tight text-ink flex items-center gap-2">
            Civil Site Clearance Synthesis Platform
            <span className="text-xs px-2 py-0.5 rounded-full font-mono bg-accent/10 text-accent border border-accent/40">
              RTO Operations
            </span>
          </h1>
          <p className="text-xs text-muted font-mono">
            Lead Resident Technical Officer (RTO) Console{projectRange ? ` • Footage ${projectRange}` : ''}
          </p>
        </div>
      </div>

      <nav aria-label="Pages" className="flex flex-wrap items-center gap-1 p-1 rounded-lg bg-canvas border border-line text-sm">
        {[
          ['overview', 'Overview'],
          ['clearance', 'Clearance'],
          ['insights', 'Insights'],
          ['cameras', 'Cameras'],
          ['baseline', 'Baseline'],
        ].map(([id, text]) => (
          <button
            key={id}
            onClick={() => onPageChange(id)}
            aria-current={page === id ? 'page' : undefined}
            className={`px-4 py-1.5 rounded-md font-medium transition ${
              page === id ? 'bg-accent text-white shadow-sm' : 'text-muted hover:text-ink hover:bg-line'
            }`}
          >
            {text}
          </button>
        ))}
      </nav>

      <div className="flex items-center gap-3">
        {onBack && (
          <button
            onClick={onBack}
            title="Return to site map"
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-canvas hover:bg-line border border-line text-xs font-mono transition"
          >
            <Map className="w-4 h-4 text-accent" />
            <span>Site map{zoneName ? ` / ${zoneName}` : ''}</span>
          </button>
        )}
        <button
          onClick={onRefresh}
          disabled={refreshing}
          title="Reload KPIs and timeline"
          className="p-1.5 rounded-lg bg-canvas hover:bg-line border border-line text-ink hover:text-ink transition disabled:opacity-50"
        >
          <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin text-accent' : ''}`} />
        </button>

        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-canvas border border-line text-xs font-mono">
          <span className={`inline-flex rounded-full h-2 w-2 ${status.dot}`}></span>
          <span>{status.text}</span>
        </div>
      </div>
    </header>
  );
}

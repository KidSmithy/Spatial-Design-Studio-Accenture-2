import React from 'react';
import { useNavigate } from 'react-router-dom';
import logo from './logo.jpg';
import { RefreshCw, ChevronDown, ChevronLeft } from 'lucide-react';
import { SITE_ZONES } from '../constants/zones';
import Hint from './Hint';
import useScrollProgress from '../useScrollProgress';
import ZoneStatusChip from './ZoneStatus';

export default function Header({
  siteId,
  tab = 'overview',
  selectedDate,
  onTabChange,
  backendReachable,
  onRefresh,
  refreshing,
  projectRange,
  hint,
  progress,
}) {
  const navigate = useNavigate();
  const { tint, progress: scrollProgress } = useScrollProgress(); // how far down the page (0–1)
  // Top bar colour: page grey (233,232,236) at the top, fading to light purple (221,214,243) as the page scrolls
  const mix = (from, to) => Math.round(from + (to - from) * tint);
  const barColour = `rgba(${mix(233, 221)}, ${mix(232, 214)}, ${mix(236, 243)}, 0.94)`;

  const status =
    backendReachable === null
      ? { text: 'Backend: CHECKING', short: 'CHECKING', dot: 'bg-concrete' }
      : backendReachable
        ? { text: 'Backend: CONNECTED', short: 'CONNECTED', dot: 'bg-positive' }
        : { text: 'Backend: UNREACHABLE', short: 'DISCONNECTED', dot: 'bg-critical' };

  const handleSiteChange = (newSiteId) => {
    if (newSiteId === siteId) return;
    const targetPath =
      tab === 'overview'
        ? `/site/${newSiteId}`
        : `/site/${newSiteId}/${tab}`;
    navigate(targetPath);
  };

  const handleTabClick = (tabId) => {
    if (onTabChange) {
      onTabChange(tabId);
      return;
    }
    const dateQuery = selectedDate ? `?date=${encodeURIComponent(selectedDate)}` : '';
    const targetPath =
      tabId === 'overview'
        ? `/site/${siteId}`
        : `/site/${siteId}/${tabId}${dateQuery}`;
    navigate(targetPath);
  };

  const navItems = [
    { id: 'overview', label: 'Overview' },
    { id: 'insights', label: siteId === 'huntington' ? 'Soil Strata & Slab' : 'Insights' },
    { id: 'daily-inspection', label: 'Daily Inspection' },
    { id: 'baseline', label: 'Baseline' },
  ];

  return (
    <>
    <header
      className="sticky top-0 z-50 backdrop-blur transition-[background-color,box-shadow] duration-300"
      style={{ backgroundColor: barColour, boxShadow: tint > 0 ? `0 6px 20px rgba(62, 50, 112, ${0.08 * tint})` : 'none' }}
    >
      <div className="max-w-[1600px] mx-auto px-10 py-4 flex flex-wrap items-center justify-between gap-3 xl:grid xl:grid-cols-[1fr_auto_1fr]">
        {/* Left: logo, then one pill holding "← Site Map | Zone N ▾" (back to the map, or switch zone) */}
        <div className="flex items-center gap-3 min-w-0">
          <img src={logo} alt="Accenture Logo" className="h-9 w-auto object-contain flex-shrink-0 rounded-lg" />
          <div className="flex items-center rounded-full border border-line bg-panel p-1 text-sm">
            <button
              type="button"
              onClick={() => navigate('/')}
              title="Back to the site map"
              className="flex items-center gap-1.5 rounded-full px-3 py-2 font-semibold text-muted hover:text-ink hover:bg-canvas transition whitespace-nowrap"
            >
              <ChevronLeft className="w-4 h-4" aria-hidden="true" />
              Site Map
            </button>
            <span className="mx-1 h-5 w-px bg-line" aria-hidden="true" />
            <div className="relative inline-flex items-center">
              <select
                value={siteId}
                onChange={(e) => handleSiteChange(e.target.value)}
                className="appearance-none rounded-full bg-transparent pl-3 pr-8 py-2 font-bold text-ink cursor-pointer outline-none hover:bg-canvas focus:ring-2 focus:ring-accent"
                aria-label="Switch zone"
              >
                {SITE_ZONES.map((z) => (
                  <option key={z.id} value={z.id}>
                    {z.name} ({z.cameraCount === 1 ? '1 camera' : `${z.cameraCount} cameras`})
                  </option>
                ))}
              </select>
              <ChevronDown className="w-4 h-4 text-muted pointer-events-none absolute right-2.5" />
            </div>
          </div>
        </div>

        {/* Centre: tabs, same look as the Site Map / Site Overview toggle */}
        <nav aria-label="Pages" className="flex items-center gap-1 p-1 rounded-full bg-panel border border-line text-sm">
          {navItems.map(({ id, label }) => {
            const isActive = tab === id || (id === 'daily-inspection' && tab === 'cameras');
            return (
              <button
                key={id}
                onClick={() => handleTabClick(id)}
                aria-current={isActive ? 'page' : undefined}
                className={`px-4 py-2 rounded-full font-semibold transition whitespace-nowrap ${
                  isActive ? 'bg-ink text-white' : 'text-muted hover:text-ink hover:bg-canvas'
                }`}
              >
                {label}
              </button>
            );
          })}
        </nav>

        {/* Right: reload, and whether the dashboard can reach the backend server (not the cameras) */}
        <div className="justify-self-end flex items-center gap-2">
          {/* Current week of this zone (its latest stored check): same white pill style as the clock on the main pages */}
          {progress?.latest && (
            <span className="flex items-center gap-2 rounded-full bg-panel border border-line pl-4 pr-1.5 py-1.5 text-sm whitespace-nowrap">
              <span className="text-muted">Current:</span>
              <b className="text-ink">Week {progress.latest.week}</b>
              <ZoneStatusChip status={progress.status} />
            </span>
          )}
          <button
            onClick={onRefresh}
            disabled={refreshing}
            title="Reload KPIs and timeline"
            aria-label="Reload KPIs and timeline"
            className="p-2 rounded-full bg-panel border border-line text-ink hover:bg-canvas transition disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin text-accent' : ''}`} />
          </button>
          <div className="flex items-center gap-2 rounded-full bg-panel border border-line px-3.5 py-2 text-xs font-semibold whitespace-nowrap" title={status.text}>
            <span className={`inline-flex rounded-full h-2 w-2 flex-shrink-0 ${status.dot}`}></span>
            {status.short === 'CONNECTED' ? 'Server online' : status.short === 'CHECKING' ? 'Checking server…' : 'Server offline'}
          </div>
        </div>
      </div>
      {/* How far down the page you are: a thin purple line along the bottom edge */}
      <div
        aria-hidden="true"
        className="absolute left-0 bottom-0 h-[3px] bg-accent transition-[width] duration-150 ease-out"
        style={{ width: `${scrollProgress * 100}%` }}
      />
    </header>
    {/* Page hint: always in this spot under the top bar. It scrolls away with the page so the fixed bar stays slim. */}
    {hint && (
      <div className="max-w-[1600px] mx-auto w-full px-10 pb-3">
        <Hint>{hint}</Hint>
      </div>
    )}
    </>
  );
}

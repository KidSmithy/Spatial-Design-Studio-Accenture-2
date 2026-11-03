import React from 'react';
import { useNavigate } from 'react-router-dom';
import { Layers, RefreshCw, Map, ChevronDown } from 'lucide-react';
import { SITE_ZONES } from '../constants/zones';

export default function Header({
  siteId,
  tab = 'overview',
  selectedDate,
  onTabChange,
  backendReachable,
  onRefresh,
  refreshing,
  projectRange,
}) {
  const navigate = useNavigate();
  const currentZone = SITE_ZONES.find((z) => z.id === siteId) || SITE_ZONES[0];

  const status =
    backendReachable === null
      ? { text: 'Backend: CHECKING', dot: 'bg-concrete' }
      : backendReachable
        ? { text: 'Backend: CONNECTED', dot: 'bg-positive' }
        : { text: 'Backend: UNREACHABLE', dot: 'bg-critical' };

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
    { id: 'clearance', label: 'Clearance' },
    { id: 'insights', label: 'Insights' },
    { id: 'cameras', label: 'Cameras' },
    { id: 'baseline', label: 'Baseline' },
  ];

  return (
    <header className="border-b border-line bg-panel backdrop-blur px-6 py-4 flex flex-wrap items-center justify-between gap-4 sticky top-0 z-50">
      <div className="flex items-center space-x-3">
        <div className="p-2.5 bg-accent/10 border border-accent/40 rounded-xl text-accent shadow-lg shadow-accent/10">
          <Layers className="w-6 h-6" />
        </div>
        <div>
          <div className="flex items-center gap-2">
            <div className="relative inline-flex items-center">
              <select
                value={siteId}
                onChange={(e) => handleSiteChange(e.target.value)}
                className="appearance-none bg-canvas border border-line hover:border-accent text-ink font-bold text-base md:text-lg rounded-lg pl-3 pr-8 py-1 transition cursor-pointer outline-none focus:ring-1 focus:ring-accent"
                aria-label="Switch Project Site"
              >
                {SITE_ZONES.map((z) => (
                  <option key={z.id} value={z.id} className="bg-panel text-ink py-1">
                    {z.name} ({z.cameraCount === 1 ? '1 Camera' : `${z.cameraCount} Cameras`})
                  </option>
                ))}
              </select>
              <ChevronDown className="w-4 h-4 text-muted pointer-events-none absolute right-2.5" />
            </div>
            <span className="text-xs px-2.5 py-0.5 rounded-full font-mono bg-accent/10 text-accent border border-accent/40 hidden md:inline-block">
              {currentZone.tag || 'Active Operations'} • {currentZone.cameraCount === 1 ? '1 Camera' : `${currentZone.cameraCount} Cameras`}
            </span>
          </div>
          <p className="text-xs text-muted font-mono mt-0.5">
            Lead Resident Technical Officer (RTO) Console{projectRange ? ` • Footage ${projectRange}` : ''}
          </p>
        </div>
      </div>

      <nav aria-label="Pages" className="flex flex-wrap items-center gap-1 p-1 rounded-lg bg-canvas border border-line text-sm">
        {navItems.map(({ id, label }) => {
          const isActive = tab === id;
          return (
            <button
              key={id}
              onClick={() => handleTabClick(id)}
              aria-current={isActive ? 'page' : undefined}
              className={`px-4 py-1.5 rounded-md font-medium transition ${
                isActive ? 'bg-accent text-white shadow-sm' : 'text-muted hover:text-ink hover:bg-line'
              }`}
            >
              {label}
            </button>
          );
        })}
      </nav>

      <div className="flex items-center gap-3">
        <button
          onClick={() => navigate('/')}
          title="Return to Master Site Map"
          className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-canvas hover:bg-line border border-line text-xs font-mono transition text-ink"
        >
          <Map className="w-4 h-4 text-accent" />
          <span>Master Site Map</span>
        </button>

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

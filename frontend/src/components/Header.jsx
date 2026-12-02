import React from 'react';
import { useNavigate } from 'react-router-dom';
import logo from './logo.jpg';
import { RefreshCw, Map, ChevronDown } from 'lucide-react';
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
    { id: 'flags', label: 'Flags' },
  ];

  return (
    <header className="border-b border-line bg-panel backdrop-blur px-4 lg:px-6 py-2.5 flex items-center justify-between gap-3 sticky top-0 z-50">
      {/* Left section: Logo, Site dropdown, subtitle */}
      <div className="flex items-center space-x-3 min-w-0 flex-shrink">
        <img src={logo} alt="Accenture Logo" className="h-10 w-auto object-contain flex-shrink-0 rounded" />
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <div className="relative inline-flex items-center">
              <select
                value={siteId}
                onChange={(e) => handleSiteChange(e.target.value)}
                className="appearance-none bg-canvas border border-line hover:border-accent text-ink font-bold text-sm md:text-base rounded-lg pl-2.5 pr-7 py-1 transition cursor-pointer outline-none focus:ring-1 focus:ring-accent max-w-[200px] sm:max-w-xs md:max-w-none truncate"
                aria-label="Switch Project Site"
              >
                {SITE_ZONES.map((z) => (
                  <option key={z.id} value={z.id} className="bg-panel text-ink py-1">
                    {z.name} ({z.cameraCount === 1 ? '1 Camera' : `${z.cameraCount} Cameras`})
                  </option>
                ))}
              </select>
              <ChevronDown className="w-3.5 h-3.5 text-muted pointer-events-none absolute right-2" />
            </div>
            <span className="text-[11px] px-2 py-0.5 rounded-full font-mono bg-accent/10 text-accent border border-accent/40 hidden xl:inline-block whitespace-nowrap">
              {currentZone.tag || 'Active Operations'} • {currentZone.cameraCount === 1 ? '1 Camera' : `${currentZone.cameraCount} Cameras`}
            </span>
          </div>
          <p className="text-[11px] text-muted font-mono mt-0.5 truncate hidden sm:block">
            Lead Resident Technical Officer (RTO) Console{projectRange ? ` • Footage ${projectRange}` : ''}
          </p>
        </div>
      </div>

      {/* Center: Tabs */}
      <nav aria-label="Pages" className="flex items-center gap-1 p-1 rounded-lg bg-canvas border border-line text-xs md:text-sm flex-shrink-0">
        {navItems.map(({ id, label }) => {
          const isActive = tab === id || (id === 'daily-inspection' && tab === 'cameras');
          return (
            <button
              key={id}
              onClick={() => handleTabClick(id)}
              aria-current={isActive ? 'page' : undefined}
              className={`px-3 md:px-4 py-1 md:py-1.5 rounded-md font-medium transition whitespace-nowrap ${
                isActive ? 'bg-accent text-white shadow-sm' : 'text-muted hover:text-ink hover:bg-line'
              }`}
            >
              {label}
            </button>
          );
        })}
      </nav>

      {/* Right: Actions & status badge */}
      <div className="flex items-center gap-2 flex-shrink-0">
        <button
          onClick={() => navigate('/')}
          title="Return to Master Site Map"
          className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-canvas hover:bg-line border border-line text-xs font-mono transition text-ink whitespace-nowrap"
        >
          <Map className="w-3.5 h-3.5 text-accent flex-shrink-0" />
          <span className="hidden md:inline">Master Site Map</span>
          <span className="md:hidden">Map</span>
        </button>

        <button
          onClick={onRefresh}
          disabled={refreshing}
          title="Reload KPIs and timeline"
          className="p-1.5 rounded-lg bg-canvas hover:bg-line border border-line text-ink hover:text-ink transition disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin text-accent' : ''}`} />
        </button>

        <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-canvas border border-line text-xs font-mono whitespace-nowrap">
          <span className={`inline-flex rounded-full h-2 w-2 flex-shrink-0 ${status.dot}`}></span>
          <span className="hidden lg:inline">{status.text}</span>
          <span className="lg:hidden">{status.short}</span>
        </div>
      </div>
    </header>
  );
}

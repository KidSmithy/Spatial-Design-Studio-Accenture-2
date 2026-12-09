import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import Header from '../components/Header';
import MonthlyClaimPanel from '../components/MonthlyClaimPanel';
import ZoneOverviewCards from '../components/ZoneOverviewCards';
import { PAYMENT_TASKS_BY_SITE, SIMULATED_PRICE_SITES } from '../components/monthlyPaymentConfig';
import DualViewport from '../components/DualViewport';
import InsightsView from '../components/InsightsView';
import { zoneProgress } from '../components/ZoneStatus';
import BaselinePage from '../components/BaselinePage';
import FlagsPage from '../components/FlagsPage';
import { SITE_ZONES } from '../constants/zones';
import { api } from '../api';

const loadingState = { data: null, error: null, loading: true };

export default function SiteConsole({ tab = 'overview' }) {
  const { siteId } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  // One-line hint under the top bar for each tab (same spot on every page)
const PAGE_HINTS = {
  overview: 'Click a week on the progress curve to open it in Insights',
  insights: "Pick a week or month, then press play to watch that day's site video",
  'daily-inspection': 'Pick a day, then press play on a camera to watch its video',
  baseline: 'Upload a different starting photo if needed, then re-measure every week',
  flags: 'Issues from the system and the Lead RTO on Telegram; open one to reply',
};

// Zones whose Overview shows the monthly payment claim
const CLAIM_ZONES = ['civil', 'spidle', 'cambridge', 'huntington'];

// Validate siteId against known zones
  const currentZone = useMemo(
    () => SITE_ZONES.find((z) => z.id === siteId),
    [siteId]
  );

  // Each result is tagged with the zone it was loaded for. Data from another zone is treated as
  // "still loading", so a zone switch never shows (or queries with) the previous zone's dates.
  const [kpiRaw, setKpi] = useState(loadingState);
  const [timelineRaw, setTimeline] = useState(loadingState);
  const kpi = kpiRaw.zone === siteId ? kpiRaw : loadingState;
  const timeline = timelineRaw.zone === siteId ? timelineRaw : loadingState;

  // Latest requested zone, so a slow response for a zone we already left is dropped
  const activeZone = useRef(siteId);
  useEffect(() => {
    activeZone.current = siteId;
  }, [siteId]);

  const request = useCallback(async (path, options, setState, zone) => {
    setState({ data: null, error: null, loading: true, zone });
    try {
      const data = await api(path, options);
      if (activeZone.current === zone) setState({ data, error: null, loading: false, zone });
      return data;
    } catch (error) {
      if (activeZone.current === zone) setState({ data: null, error, loading: false, zone });
      throw error;
    }
  }, []);
  const loadOverview = useCallback(() => {
    if (!siteId) return Promise.resolve();
    const q = `?zone=${encodeURIComponent(siteId)}`;
    return Promise.all([
      request(`/api/kpi${q}`, undefined, setKpi, siteId),
      request(`/api/timeline${q}`, undefined, setTimeline, siteId),
    ]);
  }, [request, siteId]);

  useEffect(() => {
    if (!currentZone) {
      // Unknown zone id, redirect back to master map
      navigate('/', { replace: true });
      return;
    }
    loadOverview();
  }, [currentZone, loadOverview, navigate]);

  // Lead RTO site checks arrive from Telegram: re-read the timeline every 15 s, quietly, and swap it in
  // only when a site check changed (so the page does not flicker or reset otherwise).
  useEffect(() => {
    if (!siteId) return undefined;
    const sig = (d) => JSON.stringify((d?.milestones || []).map((m) => m.site_check || null));
    const t = setInterval(async () => {
      try {
        const data = await api(`/api/timeline?zone=${encodeURIComponent(siteId)}`);
        setTimeline((prev) => (prev.zone === siteId && prev.data && sig(prev.data) !== sig(data) ? { ...prev, data } : prev));
      } catch {
        /* keep what is shown */
      }
    }, 15000);
    return () => clearInterval(t);
  }, [siteId]);

  // Selected date synced with searchParams (?date=YYYY-MM-DD)
  const urlDate = searchParams.get('date');
  const selectedDate = useMemo(() => {
    if (urlDate && timeline.data?.milestones?.some((m) => m.date === urlDate)) {
      return urlDate;
    }
    return timeline.data?.start_date || '';
  }, [urlDate, timeline.data]);

  const handleSelectDate = useCallback(
    (newDate) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (newDate) {
            next.set('date', newDate);
          } else {
            next.delete('date');
          }
          return next;
        },
        { replace: true }
      );
    },
    [setSearchParams]
  );

  const activeMilestone = timeline.data
    ? timeline.data.milestones.find((m) => m.date === selectedDate)
    : undefined;

  const projectRange = timeline.data ? `${timeline.data.start_date} – ${timeline.data.end_date}` : null;

  if (!currentZone) {
    return null;
  }

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans selection:bg-accent selection:text-white">
      <Header
        siteId={siteId}
        tab={tab}
        selectedDate={selectedDate}
        onRefresh={loadOverview}
        refreshing={kpi.loading || timeline.loading}
        projectRange={projectRange}
        hint={PAGE_HINTS[tab === 'cameras' ? 'daily-inspection' : tab] || null}
        progress={zoneProgress(timeline.data)}
      />

      <main className="flex-1 px-10 pt-2 pb-10 space-y-6 max-w-[1600px] mx-auto w-full">
        {tab === 'overview' && (
          <>
            {/* All zones use the new cards; Zones 1, 2 and 3 add their monthly claim */}
            <ZoneOverviewCards
              zone={siteId}
              kpi={kpi}
              timeline={timeline}
              selectedDate={selectedDate}
              onOpenWeek={(date) => {
                handleSelectDate(date);
                navigate(`/site/${siteId}/insights?date=${encodeURIComponent(date)}`);
              }}
            >
              {CLAIM_ZONES.includes(siteId) && (
                <MonthlyClaimPanel
                  siteId={siteId}
                  scans={timeline.data?.milestones}
                  tasks={PAYMENT_TASKS_BY_SITE[siteId]}
                  simulatedPrices={SIMULATED_PRICE_SITES.has(siteId)}
                  onViewEvidence={(scan) => {
                    handleSelectDate(scan.date);
                    navigate(`/site/${siteId}/insights?date=${encodeURIComponent(scan.date)}#progress-comparison`);
                  }}
                />
              )}
            </ZoneOverviewCards>
          </>
        )}

        {/* All zones use the new Insights layout (Huntington's soil layers and colour overlay are included) */}
        {tab === 'insights' && (
          <InsightsView
            zone={siteId}
            timeline={timeline}
            selectedDate={selectedDate}
            onSelectDate={handleSelectDate}
            onOpenCameras={(date) => {
              handleSelectDate(date);
              navigate(`/site/${siteId}/daily-inspection?date=${encodeURIComponent(date)}`);
            }}
          />
        )}

        {tab === 'baseline' && (
          <BaselinePage siteId={siteId} currentZone={currentZone} onRebuilt={loadOverview} />
        )}

        {tab === 'flags' && <FlagsPage siteId={siteId} />}

        {(tab === 'daily-inspection' || tab === 'cameras') && (
          <DualViewport
            selectedDate={selectedDate}
            onDateChange={handleSelectDate}
            bounds={timeline.data ? { min: timeline.data.start_date, max: timeline.data.end_date } : null}
            milestone={activeMilestone}
            timelineState={timeline}
          />
        )}
      </main>

      <footer className="border-t border-line bg-canvas px-6 py-4 text-xs text-muted font-mono flex flex-wrap justify-between items-center gap-2">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-accent"></span>
          <span>Spatial Design Studio • Lead Resident Technical Officer (RTO) Synthesis Platform</span>
        </div>
        <div className="flex items-center gap-4">
          <span>Site: {currentZone.name}</span>
          <span>Google ADK</span>
          <span>OpenCV</span>
        </div>
      </footer>
    </div>
  );
}

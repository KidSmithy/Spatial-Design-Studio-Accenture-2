import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import Header from '../components/Header';
import MonthlyClaimPanel from '../components/MonthlyClaimPanel';
import ZoneOverviewCards from '../components/ZoneOverviewCards';
import SoilLayersCard from '../components/SoilLayersCard';
import DualViewport from '../components/DualViewport';
import InsightsView from '../components/InsightsView';
import { zoneProgress } from '../components/ZoneStatus';
import BaselinePage from '../components/BaselinePage';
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
};

// Zones whose Overview shows the monthly payment claim
const CLAIM_ZONES = ['spidle', 'cambridge'];

// Validate siteId against known zones
  const currentZone = useMemo(
    () => SITE_ZONES.find((z) => z.id === siteId),
    [siteId]
  );

  const [kpi, setKpi] = useState(loadingState);
  const [timeline, setTimeline] = useState(loadingState);
  const [backendReachable, setBackendReachable] = useState(null);

  const request = useCallback(async (path, options, setState) => {
    setState({ data: null, error: null, loading: true });
    try {
      const data = await api(path, options);
      setBackendReachable(true);
      setState({ data, error: null, loading: false });
      return data;
    } catch (error) {
      setBackendReachable(error.backendResponded);
      setState({ data: null, error, loading: false });
      throw error;
    }
  }, []);

  const loadOverview = useCallback(() => {
    if (!siteId) return Promise.resolve();
    const q = `?zone=${encodeURIComponent(siteId)}`;
    return Promise.all([
      request(`/api/kpi${q}`, undefined, setKpi),
      request(`/api/timeline${q}`, undefined, setTimeline),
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
        backendReachable={backendReachable}
        onRefresh={loadOverview}
        refreshing={kpi.loading || timeline.loading}
        projectRange={projectRange}
        hint={PAGE_HINTS[tab === 'cameras' ? 'daily-inspection' : tab] || null}
        progress={zoneProgress(timeline.data)}
      />

      <main className="flex-1 px-10 pt-2 pb-10 space-y-6 max-w-[1600px] mx-auto w-full">
        {tab === 'overview' && (
          <>
            {/* All zones use the new cards; Zone 4 adds its soil layers, Zones 2 and 3 their monthly claim */}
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
              {CLAIM_ZONES.includes(siteId) && <MonthlyClaimPanel />}
              {siteId === 'huntington' && timeline.data?.milestones && (
                <SoilLayersCard
                  milestones={timeline.data.milestones}
                  latestWeek={kpi.data?.weeks_measured}
                  onOpenWeek={(date) => {
                    handleSelectDate(date);
                    navigate(`/site/${siteId}/insights?date=${encodeURIComponent(date)}`);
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

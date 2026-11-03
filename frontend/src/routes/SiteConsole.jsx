import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import Header from '../components/Header';
import KpiRibbon from '../components/KpiRibbon';
import VelocityCurve from '../components/VelocityCurve';
import DualViewport from '../components/DualViewport';
import InsightsPage from '../components/InsightsPage';
import ChatWidget from '../components/ChatWidget';
import InspectionChat from '../components/InspectionChat';
import BaselinePage from '../components/BaselinePage';
import ClearancePage from '../components/ClearancePage';
import { SITE_ZONES } from '../constants/zones';
import { api } from '../api';

const loadingState = { data: null, error: null, loading: true };

export default function SiteConsole({ tab = 'overview' }) {
  const { siteId } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  // Validate siteId against known zones
  const currentZone = useMemo(
    () => SITE_ZONES.find((z) => z.id === siteId),
    [siteId]
  );

  const [chatOpen, setChatOpen] = useState(false);
  const [chatPending, setChatPending] = useState(null);
  const [kpi, setKpi] = useState(loadingState);
  const [timeline, setTimeline] = useState(loadingState);
  const [investigation, setInvestigation] = useState({ data: null, error: null, loading: false });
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

  const investigate = async (date, query) => {
    setInvestigation({ data: null, error: null, loading: true });
    try {
      const data = await api('/api/investigate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          date,
          query,
          zone: siteId || 'spidle',
        }),
      });
      setBackendReachable(true);
      setInvestigation({ data, error: null, loading: false });
      return data;
    } catch (error) {
      setBackendReachable(error.backendResponded);
      setInvestigation({ data: null, error, loading: false });
      throw error;
    }
  };

  const activeMilestone = timeline.data
    ? timeline.data.milestones.find((m) => m.date === selectedDate)
    : undefined;

  const projectRange = timeline.data ? `${timeline.data.start_date} – ${timeline.data.end_date}` : null;

  const clearanceSites = useMemo(
    () => [{ id: siteId, name: currentZone ? currentZone.name : siteId, timeline }],
    [siteId, currentZone, timeline]
  );

  const handleChatPendingDone = useCallback(() => setChatPending(null), []);
  const askAI = (text) => {
    setChatOpen(true);
    setChatPending({ id: Date.now(), text });
  };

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
      />

      <main className="flex-1 p-6 space-y-6 max-w-7xl mx-auto w-full">
        {tab === 'overview' && (
          <>
            <KpiRibbon state={kpi} />

            <VelocityCurve
              state={timeline}
              selectedDate={selectedDate}
              onSelectDate={(date) => {
                handleSelectDate(date);
                navigate(`/site/${siteId}/insights?date=${encodeURIComponent(date)}`);
              }}
            />
          </>
        )}

        {tab === 'insights' && (
          <InsightsPage
            zone={siteId}
            timeline={timeline}
            selectedDate={selectedDate}
            onSelectDate={handleSelectDate}
            onAsk={askAI}
            onOpenCameras={(date) => {
              handleSelectDate(date);
              navigate(`/site/${siteId}/cameras?date=${encodeURIComponent(date)}`);
            }}
          />
        )}

        {/* Keyed by site so the filter and selected card reset when switching sites */}
        {tab === 'clearance' && <ClearancePage key={siteId} sites={clearanceSites} />}

        {tab === 'baseline' && (
          <BaselinePage siteId={siteId} currentZone={currentZone} onRebuilt={loadOverview} />
        )}

        {tab === 'cameras' && (
          <>
            <DualViewport
              selectedDate={selectedDate}
              onDateChange={handleSelectDate}
              bounds={timeline.data ? { min: timeline.data.start_date, max: timeline.data.end_date } : null}
              milestone={activeMilestone}
              investigation={investigation.data}
              timelineState={timeline}
            />

            <InspectionChat selectedDate={selectedDate} onInvestigate={investigate} />
          </>
        )}
      </main>

      <ChatWidget
        open={chatOpen}
        onOpenChange={setChatOpen}
        pending={chatPending}
        onPendingHandled={handleChatPendingDone}
      />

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

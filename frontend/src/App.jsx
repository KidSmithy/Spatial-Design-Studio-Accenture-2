import React, { useState, useEffect, useCallback } from 'react';
import Header from './components/Header';
import KpiRibbon from './components/KpiRibbon';
import VelocityCurve from './components/VelocityCurve';
import DualViewport from './components/DualViewport';
import SiteMap from './components/SiteMap';
import InsightsPage from './components/InsightsPage';
import ChatWidget from './components/ChatWidget';
import InspectionChat from './components/InspectionChat';
import BaselinePage from './components/BaselinePage';
import ClearancePage from './components/ClearancePage';
import { api } from './api';

const loading = { data: null, error: null, loading: true };

export default function App() {
  // null = show the site map (first page); otherwise the zone whose console is open
  const [selectedZone, setSelectedZone] = useState(null);
  const [page, setPage] = useState('overview');
  const [chatOpen, setChatOpen] = useState(false);
  const [chatPending, setChatPending] = useState(null);
  const [selectedDate, setSelectedDate] = useState('');
  const [kpi, setKpi] = useState(loading);
  const [timeline, setTimeline] = useState(loading);
  const [investigation, setInvestigation] = useState({ data: null, error: null, loading: false });
  // null until the first request finishes; then whether the FastAPI backend itself answered
  const [backendReachable, setBackendReachable] = useState(null);

  const request = useCallback(async (path, options, setState) => {
    setState({ data: null, error: null, loading: true });
    try {
      const data = await api(path, options);
      setBackendReachable(true);
      setState({ data, error: null, loading: false });
    } catch (error) {
      setBackendReachable(error.backendResponded);
      setState({ data: null, error, loading: false });
    }
  }, []);

  const loadOverview = useCallback(
    () => Promise.all([request('/api/kpi', undefined, setKpi), request('/api/timeline', undefined, setTimeline)]),
    [request],
  );

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  // Start on the first date of the footage once the timeline is known
  useEffect(() => {
    if (!selectedDate && timeline.data) setSelectedDate(timeline.data.start_date);
  }, [timeline.data, selectedDate]);

  // One chat question: analyse the date with the user's query. The result also fills the Daily Footage panel.
  const investigate = async (date, query) => {
    setInvestigation({ data: null, error: null, loading: true });
    try {
      const data = await api('/api/investigate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ date, query }),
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

  const handleChatPendingDone = useCallback(() => setChatPending(null), []);
  const askAI = (text) => {
    setChatOpen(true);
    setChatPending({ id: Date.now(), text });
  };

  if (!selectedZone) {
    return (
      <SiteMap
        onSelectZone={(zone) => {
          setPage('overview');
          setSelectedZone(zone);
        }}
      />
    );
  }

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans selection:bg-accent selection:text-white">
      <Header
        zoneName={selectedZone.name}
        onBack={() => setSelectedZone(null)}
        page={page}
        onPageChange={setPage}
        backendReachable={backendReachable}
        onRefresh={loadOverview}
        refreshing={kpi.loading || timeline.loading}
        projectRange={projectRange}
      />

      <main className="flex-1 p-6 space-y-6 max-w-7xl mx-auto w-full">
        {page === 'overview' && (
          <>
            <KpiRibbon state={kpi} />

            <VelocityCurve
              state={timeline}
              selectedDate={selectedDate}
              onSelectDate={(date) => {
                setSelectedDate(date);
                setPage('insights');
              }}
            />
          </>
        )}

        {page === 'insights' && (
          <InsightsPage
            timeline={timeline}
            selectedDate={selectedDate}
            onSelectDate={setSelectedDate}
            onAsk={askAI}
            onOpenCameras={(date) => {
              setSelectedDate(date);
              setPage('cameras');
            }}
          />
        )}

        {page === 'baseline' && <BaselinePage onRebuilt={loadOverview} />}

        {page === 'clearance' && <ClearancePage timeline={timeline} />}

        {page === 'cameras' && (
          <>
            <DualViewport
              selectedDate={selectedDate}
              onDateChange={setSelectedDate}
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
          <span>Google ADK</span>
          <span>OpenCV</span>
        </div>
      </footer>
    </div>
  );
}

import React, { useEffect, useMemo, useState } from 'react';
import { Camera, Layers } from 'lucide-react';
import ClearancePage from '../components/ClearancePage';
import PageToggle from '../components/PageToggle';
import { SITE_ZONES } from '../constants/zones';
import { api } from '../api';

const loadingState = { data: null, error: null, loading: true };

// Every site's zones on one Clearance page, reached from the site map's [ Site Map | Clearance ] toggle
export default function AllClearance() {
  const [timelines, setTimelines] = useState({});

  // Each site's timeline loads on its own, so one site failing still shows the others
  useEffect(() => {
    let live = true;
    const put = (id, state) => {
      if (live) setTimelines((t) => ({ ...t, [id]: state }));
    };
    SITE_ZONES.forEach((z) => {
      api(`/api/timeline?zone=${encodeURIComponent(z.id)}`).then(
        (data) => put(z.id, { data, error: null, loading: false }),
        (error) => put(z.id, { data: null, error, loading: false })
      );
    });
    return () => {
      live = false;
    };
  }, []);

  const sites = useMemo(
    () => SITE_ZONES.map((z) => ({ id: z.id, name: z.name, timeline: timelines[z.id] || loadingState })),
    [timelines]
  );

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans">
      <header className="border-b border-line bg-panel px-6 py-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 bg-accent/10 border border-accent/40 rounded-xl text-accent">
            <Layers className="w-6 h-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight">Spatial Design Studio: Site Synthesis Platform</h1>
            <p className="text-xs text-muted font-mono">Clearance across all sites • Every zone in one list</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
          <PageToggle current="clearance" />
          <span className="px-2.5 py-1 bg-emerald-500/10 text-emerald-600 border border-emerald-500/30 rounded-md font-semibold flex items-center gap-1.5">
            <Camera className="w-3.5 h-3.5" />
            3 Sites Online • 4 Synchronized Cameras
          </span>
        </div>
      </header>

      <main className="flex-1 p-6 max-w-7xl mx-auto w-full">
        <ClearancePage sites={sites} />
      </main>
    </div>
  );
}

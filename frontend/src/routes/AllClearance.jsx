import React, { useEffect, useMemo, useState } from 'react';
import logo from '../components/logo.jpg';
import SiteOverviewGroups from '../components/SiteOverviewGroups';
import PageToggle from '../components/PageToggle';
import HeaderClock from '../components/HeaderClock';
import Hint from '../components/Hint';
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
      <header>
        <div className="max-w-[1600px] mx-auto px-10 py-4 grid grid-cols-[1fr_auto_1fr] items-center gap-3">
          <div className="flex items-center gap-3 w-fit rounded-full bg-panel border border-line pl-3 pr-5 py-1.5">
            <img src={logo} alt="Accenture Logo" className="h-9 w-auto object-contain flex-shrink-0 rounded-lg" />
            <h1 className="text-[17px] font-bold leading-tight">Emilio</h1>
          </div>
          <PageToggle current="clearance" />
          <HeaderClock />
        </div>
        {/* Page hint: always in this spot, directly under the top bar */}
        <div className="max-w-[1600px] mx-auto px-10 pb-3">
          <Hint>Click a zone to open its overview</Hint>
        </div>
      </header>

      <main className="flex-1 px-10 pt-2 pb-10 max-w-[1600px] mx-auto w-full">
        <SiteOverviewGroups sites={sites} />
      </main>
    </div>
  );
}

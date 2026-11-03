import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import SiteMap from './components/SiteMap';
import SiteConsole from './routes/SiteConsole';
import AllClearance from './routes/AllClearance';

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<SiteMap />} />
        <Route path="/clearance" element={<AllClearance />} />
        <Route path="/site/:siteId" element={<SiteConsole tab="overview" />} />
        <Route path="/site/:siteId/clearance" element={<SiteConsole tab="clearance" />} />
        <Route path="/site/:siteId/insights" element={<SiteConsole tab="insights" />} />
        <Route path="/site/:siteId/cameras" element={<SiteConsole tab="cameras" />} />
        <Route path="/site/:siteId/baseline" element={<SiteConsole tab="baseline" />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

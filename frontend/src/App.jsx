import React from 'react';
import { BrowserRouter, Routes, Route, Navigate, useParams } from 'react-router-dom';
import SiteMap from './components/SiteMap';
import SiteConsole from './routes/SiteConsole';
import AllClearance from './routes/AllClearance';

function SiteClearanceRedirect() {
  const { siteId } = useParams();
  return <Navigate to={`/site/${siteId}`} replace />;
}

function SiteCamerasRedirect() {
  const { siteId } = useParams();
  return <Navigate to={`/site/${siteId}/daily-inspection`} replace />;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<SiteMap />} />
        <Route path="/clearance" element={<AllClearance />} />
        <Route path="/site/:siteId" element={<SiteConsole tab="overview" />} />
        <Route path="/site/:siteId/clearance" element={<SiteClearanceRedirect />} />
        <Route path="/site/:siteId/insights" element={<SiteConsole tab="insights" />} />
        <Route path="/site/:siteId/daily-inspection" element={<SiteConsole tab="daily-inspection" />} />
        <Route path="/site/:siteId/cameras" element={<SiteCamerasRedirect />} />
        <Route path="/site/:siteId/baseline" element={<SiteConsole tab="baseline" />} />
        <Route path="/site/:siteId/flags" element={<SiteConsole tab="flags" />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

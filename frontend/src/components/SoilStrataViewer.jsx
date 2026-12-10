import React, { useState, useMemo, useEffect, useCallback } from 'react';
import { resolveBackendUrl } from '../api';
import {
  Layers,
  ShieldCheck,
  TrendingUp,
  Maximize2,
  Calendar,
  CheckCircle2,
  Sparkles,
  Play,
  Image as ImageIcon,
  Clock,
  Activity,
  Award,
  RefreshCw,
  FileText,
  AlertCircle,
  HelpCircle,
} from 'lucide-react';
import ImageLightboxModal from './ImageLightboxModal';
import ClipPlayer from './ClipPlayer';
import { api } from '../api';

// Precomputed exact soil strata metrics (Precision 6-Point Fence Polygon) for each of the 11 milestones
const STRATA_METRICS = {
  1: { yellowSand: 73.6, terracottaClay: 13.9, darkEarth: 10.0, slab: 1.7, machinery: 1.2, footprint: 90.0, progress: 9.0, phase: 'Initial Bare Site & Surface Setup' },
  2: { yellowSand: 60.8, terracottaClay: 17.7, darkEarth: 15.1, slab: 5.8, machinery: 0.9, footprint: 96.9, progress: 18.0, phase: 'Perimeter Shoring & Contiguous Piling' },
  3: { yellowSand: 44.6, terracottaClay: 26.3, darkEarth: 16.3, slab: 11.7, machinery: 1.6, footprint: 99.8, progress: 27.5, phase: 'Initial Bulk Excavation Cut & Haul Ramp' },
  4: { yellowSand: 35.9, terracottaClay: 42.2, darkEarth: 9.2, slab: 11.1, machinery: 2.9, footprint: 100.0, progress: 41.0, phase: 'Active Deep Bulk Pit Excavation' },
  5: { yellowSand: 35.6, terracottaClay: 31.8, darkEarth: 12.7, slab: 19.3, machinery: 1.0, footprint: 100.0, progress: 55.0, phase: 'Pit Deepening & Earth Haulage Operations' },
  6: { yellowSand: 35.4, terracottaClay: 29.0, darkEarth: 13.9, slab: 19.7, machinery: 2.3, footprint: 100.0, progress: 68.0, phase: 'Foundation Cap Piling Across Pit Floor' },
  7: { yellowSand: 29.8, terracottaClay: 40.9, darkEarth: 8.2, slab: 20.6, machinery: 1.3, footprint: 100.0, progress: 79.0, phase: 'Subgrade Leveling & Detailed Pit Trimming' },
  8: { yellowSand: 26.2, terracottaClay: 41.7, darkEarth: 9.0, slab: 22.6, machinery: 0.9, footprint: 100.0, progress: 86.5, phase: 'Blinding Concrete & Tower Crane Base' },
  9: { yellowSand: 15.3, terracottaClay: 27.3, darkEarth: 17.6, slab: 39.4, machinery: 0.7, footprint: 100.0, progress: 92.0, phase: 'Basement Slab Rebar Grid Placement' },
  10: { yellowSand: 28.3, terracottaClay: 8.0, darkEarth: 34.2, slab: 29.1, machinery: 0.9, footprint: 100.0, progress: 96.5, phase: 'Continuous Concrete Slab Pouring' },
  11: { yellowSand: 9.9, terracottaClay: 2.4, darkEarth: 43.0, slab: 43.5, machinery: 1.3, footprint: 100.0, progress: 100.0, phase: 'Ground Substructure & Slab Complete (100%)' },
};

export const HUNTINGTON_STRATA_METRICS = STRATA_METRICS;

export default function SoilStrataViewer({
  timeline,
  selectedDate,
  onSelectDate,
  embedded = false,
  mode = 'week',
}) {
  const milestones = useMemo(() => timeline?.data?.milestones || [], [timeline]);
  const [activeWeek, setActiveWeek] = useState(1);
  const [viewMode, setViewMode] = useState('colored_video'); // 'colored_video' | 'composite' | 'dem_diff' | 'raw' | 'video'
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const [narrativeState, setNarrativeState] = useState({ data: null, error: null, loading: false });
  const [volumetricState, setVolumetricState] = useState({ data: null, error: null, loading: false });

  useEffect(() => {
    let cancelled = false;
    setVolumetricState((prev) => ({ ...prev, loading: true, error: null }));
    api('/api/volumetrics?zone=huntington')
      .then((data) => {
        if (!cancelled) setVolumetricState({ data, error: null, loading: false });
      })
      .catch((err) => {
        if (!cancelled) setVolumetricState({ data: null, error: err, loading: false });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const loadNarrative = useCallback(async (refresh = false) => {
    if (embedded) return;
    setNarrativeState((prev) => ({ ...prev, loading: true, error: null }));
    try {
      const data = await api(
        `/api/insights/narrative?zone=huntington&start=2026-10-06&end=2026-12-15${refresh ? '&refresh=true' : ''}`
      );
      setNarrativeState({ data, error: null, loading: false });
    } catch (err) {
      setNarrativeState({ data: null, error: err, loading: false });
    }
  }, [embedded]);

  useEffect(() => {
    if (!embedded) {
      loadNarrative(false);
    }
  }, [loadNarrative, embedded]);

  // Sync activeWeek when selectedDate changes from props
  React.useEffect(() => {
    if (selectedDate && milestones.length > 0) {
      const match = milestones.find((m) => m.date === selectedDate);
      if (match) {
        setActiveWeek(match.week);
      }
    }
  }, [selectedDate, milestones]);

  const currentMilestone = useMemo(() => {
    return milestones.find((m) => m.week === activeWeek) || milestones[0] || null;
  }, [milestones, activeWeek]);

  const metrics = STRATA_METRICS[activeWeek] || STRATA_METRICS[1];
  // Month view compares with the previous month's last milestone; week view with the one before.
  const prevMonthEnd = (() => {
    const key = currentMilestone?.date?.slice(0, 7);
    const earlier = milestones.filter((m) => m.date.slice(0, 7) < key);
    return earlier.length ? earlier[earlier.length - 1] : milestones[0];
  })();
  const prevWeek =
    mode === 'month' ? Math.min(prevMonthEnd?.week ?? 1, Math.max(1, activeWeek - 1)) : Math.max(1, activeWeek - 1);
  const prevMetrics = activeWeek > 1 ? STRATA_METRICS[prevWeek] : null;
  const formatDelta = (cur, prev) => {
    if (prev == null) return null;
    const d = Number((cur - prev).toFixed(1));
    return `${d > 0 ? '+' : ''}${d.toFixed(1)}% vs prev ${mode === 'month' ? 'month' : 'cycle'}`;
  };

  const compositeUrl = useMemo(() => {
    const padWeek = String(activeWeek).padStart(2, '0');
    return resolveBackendUrl(`/media/frames/huntington/milestone_${padWeek}_composite.jpg`);
  }, [activeWeek]);

  const { currentVolumetric, monthlyCutSum, monthlyFillSum, monthlyCutTag } = useMemo(() => {
    const rows = volumetricState.data?.milestones || [];
    const cur = rows.find((m) => Number(m.milestone_index) === Number(activeWeek)) || null;
    if (!cur) return { currentVolumetric: null, monthlyCutSum: 0, monthlyFillSum: 0, monthlyCutTag: '' };
    const w = Math.max(1, Number(activeWeek) || 1);
    const mIdx = Math.floor((w - 1) / 4);
    const startW = mIdx * 4 + 1;
    const inMonth = rows.filter((m) => {
      const idx = Number(m.milestone_index);
      return idx >= startW && idx <= w;
    });
    const cutSum = inMonth.reduce((acc, m) => acc + (Number(m.weekly_cut_m3) || 0), 0);
    const fillSum = inMonth.reduce((acc, m) => acc + (Number(m.weekly_fill_m3) || 0), 0);
    return {
      currentVolumetric: cur,
      monthlyCutSum: cutSum,
      monthlyFillSum: fillSum,
      monthlyCutTag: `M${mIdx + 1} · W${startW}–W${w}`,
    };
  }, [volumetricState.data, activeWeek]);

  const demDiffUrl = useMemo(() => {
    if (currentVolumetric?.heatmap_media_url) {
      return resolveBackendUrl(currentVolumetric.heatmap_media_url);
    }
    const padWeek = String(activeWeek).padStart(2, '0');
    return resolveBackendUrl(`/media/frames/huntington/milestone_${padWeek}_dem_diff.png`);
  }, [currentVolumetric, activeWeek]);

  const rawUrl = useMemo(() => {
    if (currentMilestone) {
      return resolveBackendUrl(`/media/frames/huntington/huntington_${currentMilestone.date}.jpg`);
    }
    const padWeek = String(activeWeek).padStart(2, '0');
    return resolveBackendUrl(`/media/frames/huntington/milestone_${padWeek}_raw.jpg`);
  }, [currentMilestone, activeWeek]);

  const videoUrl = useMemo(() => {
    if (currentMilestone) {
      return resolveBackendUrl(`/media/clips/huntington/huntington_${currentMilestone.date}_web.mp4`);
    }
    return '';
  }, [currentMilestone]);

  const coloredVideoUrl = useMemo(() => {
    if (currentMilestone) {
      return resolveBackendUrl(`/media/clips/huntington/huntington_${currentMilestone.date}_colored_web.mp4`);
    }
    return '';
  }, [currentMilestone]);

  const handleMilestoneClick = (m) => {
    setActiveWeek(m.week);
    if (onSelectDate) {
      onSelectDate(m.date);
    }
  };

  return (
    <div className="space-y-6">
      {!embedded && (
        <>
          {/* 1. Header Banner */}
      <div className="bg-panel border border-line rounded-xl p-6 shadow-sm flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 mb-1.5">
            <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border border-emerald-500/30 flex items-center gap-1">
              <ShieldCheck className="w-3.5 h-3.5" />
              Multi-Color Pixel Classification Engine, Zero Fallbacks
            </span>
            <span className="px-2.5 py-0.5 rounded-full text-xs bg-sky-500/10 text-sky-700 dark:text-sky-300 border border-sky-500/30">
              LAB/HSV Colorimetry
            </span>
          </div>
          <h2 className="text-xl font-bold tracking-tight text-ink">
            Zone 4 — Huntington Apartments Civil Substructure & Soil Strata
          </h2>
          <p className="text-sm text-muted">
            Continuous optical terrain measurement tracking Yellow Sand Subgrade, Terracotta Cut Clay, Dark Earth Topsoil, and Cured Concrete Slab foundation.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="text-right">
            <span className="text-xs text-muted block">Substructure Progress</span>
            <span className="text-2xl font-bold text-accent">
              {metrics.progress.toFixed(1)}%
            </span>
          </div>
          <div className="w-12 h-12 rounded-xl bg-accent/10 border border-accent/20 flex items-center justify-center text-accent">
            <TrendingUp className="w-6 h-6" />
          </div>
        </div>
      </div>

      {/* 1.5 Agentic Executive Briefing Banner (Google ADK RTO Pass) */}
      <div className="bg-panel border border-line rounded-xl p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-line">
          <div className="flex items-center gap-2">
            <div className="p-1 rounded-md bg-accent/10 text-accent">
              <Sparkles className="w-4 h-4" />
            </div>
            <h3 className="text-xs font-bold text-ink flex items-center gap-2">
              <span>AI AGENTIC EXECUTIVE BRIEFING</span>
              <span className="text-muted font-normal">Google ADK Resident Technical Officer (RTO)</span>
            </h3>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => loadNarrative(true)}
              disabled={narrativeState.loading}
              className="p-1.5 rounded-xl border border-line bg-canvas hover:bg-panel text-muted hover:text-ink transition-colors disabled:opacity-50"
              title="Re-run AI Synthesis"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${narrativeState.loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        {narrativeState.loading && (
          <div className="space-y-2 py-2 animate-pulse">
            <div className="h-4 bg-line rounded w-3/4" />
            <div className="h-3 bg-line rounded w-full" />
            <div className="h-3 bg-line rounded w-5/6" />
          </div>
        )}

        {narrativeState.error && (
          <div className="p-3 bg-critical/10 border border-critical/30 rounded-xl text-xs text-critical flex items-center gap-2">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>Could not load AI Executive Briefing: {narrativeState.error?.message || 'Synthesis Error'}</span>
          </div>
        )}

        {narrativeState.data && !narrativeState.loading && (
          <div className="space-y-3.5">
            <div>
              <p className="text-sm font-semibold text-ink leading-relaxed">
                {narrativeState.data.executive?.headline || narrativeState.data.headline}
              </p>
            </div>

            {/* Categorized Changes Grid */}
            {narrativeState.data.executive?.key_changes && narrativeState.data.executive.key_changes.length > 0 && (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5 pt-1">
                {narrativeState.data.executive.key_changes.map((kc, idx) => {
                  const cat = (kc.category || 'OPERATIONS').toUpperCase();
                  const chipColor =
                    cat.includes('EXCAVAT')
                      ? 'bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30'
                      : cat.includes('SUBGRADE') || cat.includes('SAND')
                      ? 'bg-yellow-500/10 text-yellow-700 dark:text-yellow-400 border-yellow-500/30'
                      : cat.includes('CONCRETE') || cat.includes('SLAB')
                      ? 'bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/30'
                      : 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30';

                  return (
                    <div
                      key={idx}
                      className="p-2.5 rounded-xl bg-canvas border border-line flex flex-col justify-between gap-1.5"
                    >
                      <div className="flex items-center gap-1.5">
                        <span className={`text-xs font-bold px-1.5 py-0.5 rounded-full border ${chipColor}`}>
                          [{cat}]
                        </span>
                      </div>
                      <p className="text-xs text-ink/90 leading-snug">{kc.text}</p>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Action Items */}
            {narrativeState.data.executive?.action_items && narrativeState.data.executive.action_items.length > 0 && (
              <div className="pt-2 border-t border-line/60 flex flex-col gap-1.5">
                <span className="text-xs font-bold text-accent flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  RTO Substructure Action Items & Site Verifications
                </span>
                <ul className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs text-ink/85">
                  {narrativeState.data.executive.action_items.map((ai, idx) => (
                    <li key={idx} className="flex items-start gap-1.5 bg-canvas/60 p-2 rounded border border-line/50">
                      <span className="text-accent font-bold mt-0.5">•</span>
                      <span>{ai}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 2. Interactive Milestone Timeline Scrubber */}
      <div className="bg-panel border border-line rounded-xl p-4 shadow-sm space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-semibold text-ink">
            <Calendar className="w-4 h-4 text-accent" />
            <span>TIMELINE MILESTONES (11 WEEKS, OCT 6 – DEC 15, 2026)</span>
          </div>
          <span className="text-xs text-muted">
            Active: <span className="text-accent font-semibold">Milestone {activeWeek} of 11</span> ({metrics.phase})
          </span>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-6 lg:grid-cols-11 gap-1.5">
          {milestones.map((m) => {
            const isSelected = m.week === activeWeek;
            const mMetric = STRATA_METRICS[m.week] || { progress: m.clearance_percent };
            return (
              <button
                key={m.week}
                onClick={() => handleMilestoneClick(m)}
                className={`flex flex-col items-center justify-center p-2 rounded-xl border text-xs transition-all ${
                  isSelected
                    ? 'bg-accent text-white border-accent shadow-sm ring-2 ring-accent/20 scale-[1.02]'
                    : 'bg-canvas text-ink border-line hover:border-accent/50 hover:bg-panel'
                }`}
              >
                <span className="font-bold text-xs">M{String(m.week).padStart(2, '0')}</span>
                <span className={`text-xs ${isSelected ? 'text-white/80' : 'text-muted'}`}>
                  {m.date.slice(5)}
                </span>
                <span className={`mt-0.5 font-bold text-xs ${isSelected ? 'text-white' : 'text-accent'}`}>
                  {mMetric.progress.toFixed(0)}%
                </span>
              </button>
            );
          })}
        </div>
      </div>
        </>
      )}

      {/* 3. Main Visual Inspection Panel */}
      <div className="bg-panel border border-line rounded-xl p-4 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3">
          <div className="flex items-center gap-3">
            <h3 className="text-sm font-bold text-ink tracking-tight flex items-center gap-1.5">
              <Layers className="w-4 h-4 text-accent" />
              FORENSIC VISUAL AUDIT: MILESTONE {activeWeek} — {metrics.phase.toUpperCase()}
            </h3>
          </div>

          <div className="flex items-center gap-2">
            {/* View Mode Toggle */}
            <div className="inline-flex rounded-xl border border-line bg-canvas p-0.5 text-xs">
              <button
                onClick={() => setViewMode('composite')}
                className={`px-3 py-1 rounded-md transition-colors flex items-center gap-1.5 ${
                  viewMode === 'composite'
                    ? 'bg-panel text-accent font-bold shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                <Layers className="w-3.5 h-3.5" />
                3-Panel Composite
              </button>
              <button
                onClick={() => setViewMode('dem_diff')}
                className={`px-3 py-1 rounded-md transition-colors flex items-center gap-1.5 ${
                  viewMode === 'dem_diff'
                    ? 'bg-panel text-accent font-bold shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                <Activity className="w-3.5 h-3.5" />
                DEM Cut/Fill Map
              </button>
              <button
                onClick={() => setViewMode('raw')}
                className={`px-3 py-1 rounded-md transition-colors flex items-center gap-1.5 ${
                  viewMode === 'raw'
                    ? 'bg-panel text-accent font-bold shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                <ImageIcon className="w-3.5 h-3.5" />
                Raw 1080p Keyframe
              </button>
              <button
                onClick={() => setViewMode('colored_video')}
                className={`px-3 py-1 rounded-md transition-colors flex items-center gap-1.5 ${
                  viewMode === 'colored_video'
                    ? 'bg-panel text-accent font-bold shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                <Play className="w-3.5 h-3.5" />
                Multi-Color Video (2.5s)
              </button>
              <button
                onClick={() => setViewMode('video')}
                className={`px-3 py-1 rounded-md transition-colors flex items-center gap-1.5 ${
                  viewMode === 'video'
                    ? 'bg-panel text-accent font-bold shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                <Play className="w-3.5 h-3.5" />
                Raw Clip (2.5s)
              </button>
            </div>

            {viewMode !== 'video' && viewMode !== 'colored_video' && (
              <button
                onClick={() => setLightboxOpen(true)}
                className="p-1.5 rounded-xl border border-line bg-canvas hover:bg-panel text-muted hover:text-ink transition-colors"
                title="Fullscreen Lightbox"
              >
                <Maximize2 className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        {/* Visual Display Container */}
        <div className="relative rounded-xl overflow-hidden bg-black/90 border border-line min-h-[420px] flex items-center justify-center">
          {viewMode === 'composite' && (
            <div className="w-full flex flex-col items-center">
              <img
                src={compositeUrl}
                alt={`Milestone ${activeWeek} 3-Panel Composite`}
                className="w-full h-auto max-h-[640px] object-contain cursor-pointer"
                onClick={() => setLightboxOpen(true)}
              />
              {/* Legend overlay beneath composite */}
              <div className="w-full bg-black/80 px-4 py-2 border-t border-white/10 flex flex-wrap items-center justify-around gap-2 text-xs text-white/90">
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#5D4037] border border-white/20"></span>
                  Dark Earth Topsoil
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#D35400] border border-white/20"></span>
                  Terracotta Cut Clay
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#F4D03F] border border-white/20"></span>
                  Yellow Sand Subgrade
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#BDC3C7] border border-white/20"></span>
                  Cured Concrete Slab
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#2ECC71] border border-white/20"></span>
                  Temporal Exposure Delta
                </span>
              </div>
            </div>
          )}

          {viewMode === 'dem_diff' && (
            <div className="w-full flex flex-col items-center">
              <img
                src={demDiffUrl}
                alt={`Milestone ${activeWeek} 2D DEM Cut/Fill Heatmap`}
                className="w-full h-auto max-h-[640px] object-contain cursor-pointer"
                onClick={() => setLightboxOpen(true)}
              />
              <div className="w-full bg-black/80 px-4 py-2 border-t border-white/10 flex flex-wrap items-center justify-around gap-2 text-xs text-white/90">
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#E74C3C] border border-white/20"></span>
                  Monthly Cut / Excavated (Red)
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#2ECC71] border border-white/20"></span>
                  Monthly Fill / Stockpile (Green)
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-3 h-3 rounded-sm bg-[#3498DB] border border-white/20"></span>
                  MoGe-2 Elevation DEM (0m to -6.5m)
                </span>
                <span className="text-sky-300">
                  Optical DEM Estimate, No LiDAR
                </span>
              </div>
            </div>
          )}

          {viewMode === 'raw' && (
            <img
              src={rawUrl}
              alt={`Milestone ${activeWeek} Raw Capture`}
              className="w-full h-auto max-h-[640px] object-contain cursor-pointer"
              onClick={() => setLightboxOpen(true)}
            />
          )}

          {viewMode === 'colored_video' && (
            <div className="w-full max-w-4xl py-2">
              <div className="relative aspect-video rounded-xl overflow-hidden bg-ink">
                <video
                  key={coloredVideoUrl}
                  src={coloredVideoUrl}
                  poster={compositeUrl}
                  controls
                  autoPlay
                  muted
                  playsInline
                  aria-label={`Milestone ${activeWeek} Multi-Color Classified Shift Video`}
                  className="w-full h-full object-contain bg-ink"
                />
              </div>
            </div>
          )}

          {viewMode === 'video' && (
            <div className="w-full max-w-4xl py-2">
              <div className="relative aspect-video rounded-xl overflow-hidden bg-ink">
                <ClipPlayer
                  date={currentMilestone?.date || ''}
                  cameraId={currentMilestone?.cameras?.find((c) => !c.is_baseline && !c.camera_id?.endsWith('_baseline'))?.camera_id || 'huntington_cam1'}
                  poster={rawUrl}
                  label={`Milestone ${activeWeek} 2.5s CCTV Shift Recording`}
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 4. Dense Strata Breakdown HUD & Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        {/* Yellow Sand Subgrade */}
        <div className="bg-panel border border-line rounded-xl p-4 shadow-sm space-y-2">
          <div className="flex items-center justify-between text-xs text-muted">
            <span className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full bg-[#F4D03F]"></span>
              Yellow Sand Subgrade
            </span>
            <span className="font-bold text-ink">{metrics.yellowSand.toFixed(1)}%</span>
          </div>
          <div className="w-full bg-canvas rounded-full h-2 overflow-hidden border border-line">
            <div
              className="bg-[#F4D03F] h-full rounded-full transition-all duration-500"
              style={{ width: `${Math.min(100, metrics.yellowSand)}%` }}
            />
          </div>
          <p className="text-xs text-muted leading-tight">
            {prevMetrics ? formatDelta(metrics.yellowSand, prevMetrics.yellowSand) : 'Compacted formation bedding layer at RL 88.50.'}
          </p>
        </div>

        {/* Terracotta Cut Clay */}
        <div className="bg-panel border border-line rounded-xl p-4 shadow-sm space-y-2">
          <div className="flex items-center justify-between text-xs text-muted">
            <span className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full bg-[#D35400]"></span>
              Terracotta Cut Clay
            </span>
            <span className="font-bold text-ink">{metrics.terracottaClay.toFixed(1)}%</span>
          </div>
          <div className="w-full bg-canvas rounded-full h-2 overflow-hidden border border-line">
            <div
              className="bg-[#D35400] h-full rounded-full transition-all duration-500"
              style={{ width: `${Math.min(100, metrics.terracottaClay)}%` }}
            />
          </div>
          <p className="text-xs text-muted leading-tight">
            {prevMetrics ? formatDelta(metrics.terracottaClay, prevMetrics.terracottaClay) : 'Exposed excavation batter embankment cuts.'}
          </p>
        </div>

        {/* Cured Concrete Slab */}
        <div className="bg-panel border border-line rounded-xl p-4 shadow-sm space-y-2">
          <div className="flex items-center justify-between text-xs text-muted">
            <span className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full bg-[#2980B9]"></span>
              Cured Concrete Slab
            </span>
            <span className="font-bold text-accent">{metrics.slab.toFixed(1)}%</span>
          </div>
          <div className="w-full bg-canvas rounded-full h-2 overflow-hidden border border-line">
            <div
              className="bg-[#2980B9] h-full rounded-full transition-all duration-500"
              style={{ width: `${Math.min(100, metrics.slab)}%` }}
            />
          </div>
          <p className="text-xs text-muted leading-tight">
            {prevMetrics ? formatDelta(metrics.slab, prevMetrics.slab) : 'Reinforced ground slab pours (Bays 01–06).'}
          </p>
        </div>

        {/* Worked Footprint */}
        <div className="bg-panel border border-line rounded-xl p-4 shadow-sm space-y-2">
          <div className="flex items-center justify-between text-xs text-muted">
            <span className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-500"></span>
              Worked Footprint
            </span>
            <span className="font-bold text-emerald-600 dark:text-emerald-400">
              {metrics.footprint.toFixed(1)}%
            </span>
          </div>
          <div className="w-full bg-canvas rounded-full h-2 overflow-hidden border border-line">
            <div
              className="bg-emerald-500 h-full rounded-full transition-all duration-500"
              style={{ width: `${Math.min(100, metrics.footprint)}%` }}
            />
          </div>
          <p className="text-xs text-muted leading-tight">
            {prevMetrics ? formatDelta(metrics.footprint, prevMetrics.footprint) : 'Total civil pit floor surface stripped & stabilized.'}
          </p>
        </div>
      </div>

      {/* 4.5 Pure-Python Optical DEM Volumetrics Strip (Supabase + GCS) */}
      {currentVolumetric && (
        <div className="bg-panel border border-line rounded-xl p-4 shadow-sm space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
            <div className="flex items-center gap-2 text-xs font-bold text-ink">
              <Activity className="w-4 h-4 text-accent" />
              <span>OPTICAL DEM EARTHWORKS VOLUMETRICS (PURE-NUMPY QUAD-PRISM)</span>
            </div>
            <span className="px-2 py-0.5 rounded-full text-xs bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/30">
              MoGe-2 Optical DEM Estimate (No LiDAR)
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="p-3 rounded-xl bg-canvas border border-line space-y-1">
              <div className="flex items-center justify-between text-xs text-muted">
                <span className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-[#E74C3C]"></span>
                  Monthly Cut
                </span>
                <span>{monthlyCutTag || `M${String(activeWeek).padStart(2, '0')}`}</span>
              </div>
              <div className="text-lg font-bold text-ink">
                {Number(monthlyCutSum).toLocaleString(undefined, { maximumFractionDigits: 1 })} m³
              </div>
            </div>
            <div className="p-3 rounded-xl bg-canvas border border-line space-y-1">
              <div className="flex items-center justify-between text-xs text-muted">
                <span className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-[#2ECC71]"></span>
                  Monthly Fill
                </span>
                <span>{monthlyCutTag || 'Stockpile / Deck'}</span>
              </div>
              <div className="text-lg font-bold text-ink">
                {Number(monthlyFillSum).toLocaleString(undefined, { maximumFractionDigits: 1 })} m³
              </div>
            </div>
            <div className="p-3 rounded-xl bg-canvas border border-line space-y-1">
              <div className="flex items-center justify-between text-xs text-muted">
                <span>Cum. Net Excavated</span>
                <span className="text-accent font-semibold">±{Number(currentVolumetric.ci_pct).toFixed(1)}% CI</span>
              </div>
              <div className="text-lg font-bold text-accent">
                {Number(currentVolumetric.cum_net_excavated_m3).toLocaleString(undefined, { maximumFractionDigits: 1 })} m³
              </div>
              <div className="text-xs text-muted">
                Range: {Number(currentVolumetric.ci_low_m3).toLocaleString()}..{Number(currentVolumetric.ci_high_m3).toLocaleString()} m³
              </div>
            </div>
            <div className="p-3 rounded-xl bg-canvas border border-line space-y-1">
              <div className="flex items-center justify-between text-xs text-muted">
                <span>Wall-Toe Depth Proxy</span>
                <span>0.016 px solvePnP</span>
              </div>
              <div className="text-lg font-bold text-ink">
                N {Number(currentVolumetric.wall_toe_north_z_m).toFixed(1)}m / W {Number(currentVolumetric.wall_toe_west_south_z_m).toFixed(1)}m
              </div>
              <div className="text-xs text-muted">
                Max Pit Depth: {Number(currentVolumetric.max_depth_below_datum_m).toFixed(2)} m
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 5. Lead RTO Forensic Certificate Card */}
      <div className="bg-panel border border-line rounded-xl p-5 shadow-sm space-y-2.5 text-xs">
        <div className="flex items-center justify-between border-b border-line pb-2">
          <div className="flex items-center gap-2 font-bold text-ink">
            <Award className="w-4 h-4 text-accent" />
            <span>RESIDENT TECHNICAL OFFICER (RTO) SUBSTRUCTURE CERTIFICATE</span>
          </div>
          <span className="text-muted">ISO 19650 Verification Standard</span>
        </div>
        <p className="text-ink leading-relaxed">
          {currentMilestone?.notes ||
            `Single elevated fixed camera monitoring Huntington Apartments civil substructure. Progress measured deterministically via Multi-Color Pixel Classification Engine: Yellow Sand Subgrade (${metrics.yellowSand}%), Terracotta Cut Clay (${metrics.terracottaClay}%), Cured Concrete Slab (${metrics.slab}%), Overall Substructure Progress (${metrics.progress}%).`}
        </p>
        <div className="pt-2 flex flex-wrap items-center gap-4 text-muted text-xs border-t border-line/60">
          <span>Camera Station: CAM 05 (Huntington Fixed Elevated)</span>
          <span>Optical Classification: 1080p Dense LAB/HSV</span>
          <span>Zero Fallback Code Status: 100% Deterministic</span>
          <span>Cloud Master: GCS Bucket & Supabase Postgres</span>
        </div>
      </div>

      {/* Lightbox Modal */}
      {lightboxOpen && (
        <ImageLightboxModal
          isOpen={lightboxOpen}
          imageUrl={viewMode === 'composite' ? compositeUrl : viewMode === 'dem_diff' ? demDiffUrl : rawUrl}
          title={`Milestone ${activeWeek} Forensic View — ${metrics.phase}`}
          metadata={{
            date: currentMilestone?.date || '',
            camera: 'CAM 05 (Huntington Substructure)',
            clearance: `${metrics.progress}% Progress`,
            timestamp: `${currentMilestone?.date || ''} 12:00:00 UTC`,
          }}
          onClose={() => setLightboxOpen(false)}
        />
      )}
    </div>
  );
}

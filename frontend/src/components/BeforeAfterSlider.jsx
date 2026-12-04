import React, { useState, useRef, useCallback, useEffect } from 'react';
import { SPIDLE_WEEK_MODELS, nearestSpidleStage, spidleClearedAfterLastStage } from '../constants/spidleStages';
import {
  Columns,
  Maximize2,
  Minimize2,
  ShieldCheck,
  TrendingUp,
  Layers,
  Camera,
  TreePine,
  Shovel,
  Building2,
} from 'lucide-react';
import ImageLightboxModal from './ImageLightboxModal';

/**
 * BeforeAfterSlider
 * 
 * Provides Lead RTOs with clear visual verification and quantification:
 * - Interactive draggable split wipe (Baseline vs Current Milestone)
 * - Compact default display with optional enlargement
 * - Side-by-side comparison mode
 * - Camera perspective switching (Cam 1 / Cam 2)
 * - Zone-aware delta metrics (Demolition teardown vs Civil vegetation)
 * - Native 1280x720 detail inspection lightbox
 */
const pad2 = (n) => String(n).padStart(2, '0');

// Rendered images of each site's 3D model: the intact building and the model for a given milestone.
const MODEL_RENDERS = {
  cambridge: ({ week }) =>
    week >= 1 && week <= 14
      ? { before: '/model-renders/cambridge/week01.jpg', now: `/model-renders/cambridge/week${pad2(week)}.jpg` }
      : null,
  spidle: ({ week, date, clearance_percent: cleared }) =>
    // Weeks 1 to 4 have their own renders (photoreal building and that week's rubble), compared with week 1.
    SPIDLE_WEEK_MODELS[week]
      ? { before: '/model-renders/spidle/week01.jpg', now: `/model-renders/spidle/week${pad2(week)}.jpg` }
      : date
      ? {
          before: '/model-renders/spidle/stage01.jpg',
          now: spidleClearedAfterLastStage(date, cleared)
            ? '/model-renders/spidle/stage09_cleared.jpg'
            : `/model-renders/spidle/stage${pad2(nearestSpidleStage(date))}.jpg`,
        }
      : null,
};

export default function BeforeAfterSlider({
  milestone,
  baselineCameras = [],
  zone = 'civil',
  className = '',
}) {
  const [sliderPos, setSliderPos] = useState(50); // percentage 0 - 100
  const [isDragging, setIsDragging] = useState(false);
  const [mode, setMode] = useState('split'); // 'split' | 'side-by-side'
  const [size, setSize] = useState('compact'); // 'compact' | 'expanded'
  const [activeCamIndex, setActiveCamIndex] = useState(0);
  const [lightboxImage, setLightboxImage] = useState(null);
  const containerRef = useRef(null);

  const isDemolition = zone === 'spidle' || zone === 'cambridge';

  // Camera readings for this milestone. The Day 1 reference camera is left out: it always reads the
  // baseline date and 0%, so using it here showed the wrong date and percentage for every later week.
  const milestoneCameras = (milestone?.cameras || []).filter(
    (c) => !c.is_baseline && !c.camera_id?.endsWith('_baseline')
  );

  // Active camera reading
  const activeCamera = milestoneCameras[activeCamIndex] || milestoneCameras[0];
  const cameraId = activeCamera?.camera_id || 'cam1';

  // Find baseline image for active camera
  const matchingBaseline = baselineCameras.find((b) => b.camera_id === cameraId);
  // Sites with rendered images of the 3D model compare the intact model with this week's model instead of camera
  // photos. Images are in frontend/public/model-renders/<site>/. Cambridge has one per week; Spidle has one per
  // dated stage, so the stage closest to the week's date is shown; weeks measured fully demolished after the
  // last stage show the cleared site. Spidle weeks 1 to 4 have one image per week (weekNN.jpg).
  const modelRender = MODEL_RENDERS[zone] ? MODEL_RENDERS[zone](milestone || {}) : null;
  const useModel = Boolean(modelRender);
  const baselineUrl = useModel ? modelRender.before : activeCamera?.baseline_frame_url || matchingBaseline?.image_url || '';
  const currentUrl = useModel ? modelRender.now : activeCamera?.frame_url || '';

  const baselineTime = matchingBaseline?.taken_at || (isDemolition ? 'Pre-Demolition' : 'Baseline Day 1');
  const currentTime = activeCamera?.timestamp || milestone?.date || '';

  // Clearance values
  const currentClearance = activeCamera?.clearance_pct ?? milestone?.clearance_percent ?? 0;
  const baselineClearance = matchingBaseline?.anchor_percent ?? 0;
  const deltaClearance = Math.max(0, currentClearance - baselineClearance);

  const scrapingPct = activeCamera?.surface_scraped_pct ?? milestone?.surface_scraped_pct ?? 0;
  const treesBoxed = activeCamera?.boxed_trees_visible ?? milestone?.trees_boxed ?? 0;

  // Handle drag for split wipe
  const handleMove = useCallback((clientX) => {
    if (!containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    const x = clientX - rect.left;
    const pct = Math.max(0, Math.min(100, (x / rect.width) * 100));
    setSliderPos(pct);
  }, []);

  const handleTouchMove = useCallback((e) => {
    if (e.touches && e.touches[0]) {
      handleMove(e.touches[0].clientX);
    }
  }, [handleMove]);

  const handleMouseMove = useCallback((e) => {
    if (isDragging) {
      handleMove(e.clientX);
    }
  }, [isDragging, handleMove]);

  const handleMouseUp = useCallback(() => {
    setIsDragging(false);
  }, []);

  useEffect(() => {
    if (isDragging) {
      window.addEventListener('mousemove', handleMouseMove);
      window.addEventListener('mouseup', handleMouseUp);
      window.addEventListener('touchmove', handleTouchMove);
      window.addEventListener('touchend', handleMouseUp);
    }
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
      window.removeEventListener('touchmove', handleTouchMove);
      window.removeEventListener('touchend', handleMouseUp);
    };
  }, [isDragging, handleMouseMove, handleMouseUp, handleTouchMove]);

  if (!currentUrl && !baselineUrl) {
    return (
      <div className="bg-panel border border-line rounded-xl p-4 text-center text-xs text-muted">
        Visual evidence is not available for this milestone.
      </div>
    );
  }

  const beforeLabel = isDemolition
    ? `Pre-Demolition${matchingBaseline?.taken_at ? `: ${matchingBaseline.taken_at}` : ''}`
    : `Baseline: ${baselineTime} (${baselineClearance.toFixed(1)}%)`;

  const afterLabel = isDemolition
    ? `Demolition: ${currentTime} (${currentClearance.toFixed(1)}%)`
    : `Current: ${currentTime} (${currentClearance.toFixed(1)}%)`;

  return (
    <section
      aria-label="RTO Visual Progress Verification"
      className={`bg-panel border border-line rounded-xl p-4 md:p-5 space-y-3.5 shadow-sm ${className}`}
    >
      {/* Header bar: Title, Camera Selector, Size & Mode Switch */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 pb-2.5 border-b border-line">
        <div className="flex items-center gap-2">
          {isDemolition ? (
            <Building2 className="w-4 h-4 text-accent" />
          ) : (
            <Layers className="w-4 h-4 text-accent" />
          )}
          <div>
            <h3 className="text-sm font-semibold text-ink uppercase tracking-wide">
              {isDemolition ? 'Demolition Teardown Verification' : 'Physical Clearance Verification'}
            </h3>
            <p className="text-xs text-muted">
              {isDemolition
                ? `Milestone ${milestone?.week ? `Week ${milestone.week}` : ''} (${milestone?.date || ''}) · Pre-Demolition vs. Current Footprint`
                : `Interactive Baseline vs. Milestone ${milestone?.week ? `Week ${milestone.week}` : ''} (${milestone?.date || ''})`}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Camera Perspective Tabs (if multi-camera) */}
          {milestoneCameras.length > 1 && (
            <div className="inline-flex rounded-lg border border-line p-0.5 bg-canvas text-xs font-medium">
              {milestoneCameras.map((cam, idx) => (
                <button
                  key={cam.camera_id}
                  onClick={() => setActiveCamIndex(idx)}
                  className={`px-2 py-0.5 rounded-md transition flex items-center gap-1.5 ${
                    activeCamIndex === idx
                      ? 'bg-panel text-ink shadow-xs font-semibold'
                      : 'text-muted hover:text-ink'
                  }`}
                >
                  <Camera className="w-3 h-3" />
                  {cam.camera_label || `Cam ${idx + 1}`}
                  {cam.status !== 'ACTIVE' && (
                    <span className="w-1.5 h-1.5 rounded-full bg-critical" title="Offline" />
                  )}
                </button>
              ))}
            </div>
          )}

          {/* Mode Switch (Split Wipe vs Side-by-Side) */}
          <div className="inline-flex rounded-lg border border-line p-0.5 bg-canvas text-xs">
            <button
              onClick={() => setMode('split')}
              className={`px-2 py-1 rounded-md transition flex items-center gap-1 ${
                mode === 'split'
                  ? 'bg-panel text-ink shadow-xs font-semibold'
                  : 'text-muted hover:text-ink'
              }`}
              title="Interactive Wipe Slider"
            >
              <Columns className="w-3.5 h-3.5" /> Split
            </button>
            <button
              onClick={() => setMode('side-by-side')}
              className={`px-2 py-1 rounded-md transition flex items-center gap-1 ${
                mode === 'side-by-side'
                  ? 'bg-panel text-ink shadow-xs font-semibold'
                  : 'text-muted hover:text-ink'
              }`}
              title="Side-by-Side Comparison"
            >
              <Layers className="w-3.5 h-3.5" /> Side-by-Side
            </button>
          </div>

          {/* Size Switch (Compact vs Enlarge) */}
          <button
            onClick={() => setSize(size === 'compact' ? 'expanded' : 'compact')}
            className="px-2.5 py-1 rounded-lg border border-line bg-canvas hover:bg-line text-xs text-muted hover:text-ink transition flex items-center gap-1.5 font-medium"
            title={size === 'compact' ? 'Enlarge comparison view' : 'Make comparison view compact'}
          >
            {size === 'compact' ? (
              <>
                <Maximize2 className="w-3.5 h-3.5 text-accent" />
                <span className="hidden sm:inline">Enlarge</span>
              </>
            ) : (
              <>
                <Minimize2 className="w-3.5 h-3.5 text-accent" />
                <span className="hidden sm:inline">Compact</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Quantitative Delta Ribbon */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 bg-canvas/60 p-2.5 rounded-lg border border-line/70 text-xs">
        <div>
          <span className="text-[10px] uppercase font-mono text-muted tracking-wider block">
            {isDemolition ? 'Superstructure Cleared' : 'Total Cleared'}
          </span>
          <div className="flex items-baseline gap-1.5 mt-0.5">
            <span className="text-base font-bold text-ink">{currentClearance.toFixed(1)}%</span>
            <span className="text-[11px] font-semibold text-accent font-mono">
              (+{deltaClearance.toFixed(1)} pts)
            </span>
          </div>
        </div>

        <div>
          <span className="text-[10px] uppercase font-mono text-muted tracking-wider block">
            {isDemolition ? 'Debris & Scraping' : 'Surface Scraped'}
          </span>
          <div className="flex items-baseline gap-1.5 mt-0.5">
            <span className="text-base font-bold text-ink">{scrapingPct.toFixed(1)}%</span>
            <Shovel className="w-3 h-3 text-muted" />
          </div>
        </div>

        <div>
          <span className="text-[10px] uppercase font-mono text-muted tracking-wider block">
            {isDemolition ? 'Site Demolition State' : 'Trees Protected'}
          </span>
          <div className="flex items-baseline gap-1.5 mt-0.5">
            <span className="text-base font-bold text-ink">
              {isDemolition ? (currentClearance >= 90 ? 'Razed' : 'In Progress') : treesBoxed}
            </span>
            {isDemolition ? (
              <Building2 className="w-3 h-3 text-accent" />
            ) : (
              <TreePine className="w-3 h-3 text-forest" />
            )}
          </div>
        </div>

        <div>
          <span className="text-[10px] uppercase font-mono text-muted tracking-wider block">
            Arbiter Ground Truth
          </span>
          <div className="mt-0.5">
            <span
              className={`inline-flex items-center gap-1 text-[10px] font-mono font-bold px-1.5 py-0.5 rounded border uppercase ${
                milestone?.verdict === 'CONCURRENT_AGREEMENT'
                  ? 'bg-forest/10 text-forest border-forest/30'
                  : milestone?.verdict === 'DISPUTE'
                  ? 'bg-critical/10 text-critical border-critical/30'
                  : 'bg-muted/10 text-muted border-line'
              }`}
            >
              <ShieldCheck className="w-3 h-3" />
              {milestone?.verdict ? milestone.verdict.replace(/_/g, ' ') : 'VERIFIED'}
            </span>
          </div>
        </div>
      </div>

      {/* Visual Viewer Area */}
      {mode === 'split' ? (
        <div
          ref={containerRef}
          onMouseDown={() => setIsDragging(true)}
          onTouchStart={() => setIsDragging(true)}
          className={`relative overflow-hidden rounded-lg border border-line bg-canvas select-none cursor-ew-resize group transition-all duration-200 ${
            size === 'compact'
              ? 'max-w-2xl mx-auto aspect-[16/10] max-h-[320px]'
              : 'w-full aspect-video'
          }`}
        >
          {/* After (Current Milestone) Image - Base layer */}
          {currentUrl ? (
            <img
              src={currentUrl}
              alt="Current Milestone View"
              className="absolute inset-0 w-full h-full object-cover pointer-events-none"
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-xs text-muted">
              Current milestone frame unavailable
            </div>
          )}

          {/* After Label */}
          <div className="absolute top-2.5 right-2.5 z-10 bg-black/75 backdrop-blur-xs text-white text-[10px] font-mono px-2 py-0.5 rounded shadow-sm border border-white/10 pointer-events-none">
            {afterLabel}
          </div>

          {/* Before (Pre-Demolition / Baseline) Image - Clipped top layer */}
          <div
            className="absolute inset-0 overflow-hidden pointer-events-none"
            style={{ clipPath: `inset(0 ${100 - sliderPos}% 0 0)` }}
          >
            {baselineUrl ? (
              <img
                src={baselineUrl}
                alt="Before View"
                className="absolute inset-0 w-full h-full object-cover"
              />
            ) : (
              <div className="absolute inset-0 flex items-center justify-center text-xs text-muted bg-panel/80">
                Pre-demolition frame unavailable
              </div>
            )}
          </div>

          {/* Before Label */}
          <div
            className="absolute top-2.5 left-2.5 z-10 bg-black/75 backdrop-blur-xs text-white text-[10px] font-mono px-2 py-0.5 rounded shadow-sm border border-white/10 pointer-events-none"
            style={{ opacity: sliderPos > 12 ? 1 : 0 }}
          >
            {beforeLabel}
          </div>

          {/* Draggable Divider Line & Handle */}
          <div
            className="absolute top-0 bottom-0 z-20 w-0.5 bg-white shadow-[0_0_8px_rgba(0,0,0,0.6)]"
            style={{ left: `${sliderPos}%` }}
          >
            <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-6 h-6 rounded-full bg-panel text-ink border border-line shadow-md flex items-center justify-center text-[10px] font-bold">
              ⇄
            </div>
          </div>

          {/* Fullscreen Inspector Button */}
          <button
            onClick={(e) => {
              e.stopPropagation();
              setLightboxImage({
                src: currentUrl,
                title: `${activeCamera?.camera_label || 'Site Camera'} - ${currentTime}`,
                meta: isDemolition
                  ? `${currentClearance.toFixed(1)}% Superstructure Cleared`
                  : `${currentClearance.toFixed(1)}% Cleared | Baseline: ${baselineClearance.toFixed(1)}%`,
              });
            }}
            className="absolute bottom-2.5 right-2.5 z-10 bg-black/60 hover:bg-black/80 text-white p-1.5 rounded transition shadow-sm"
            title="Inspect full 1280x720 frame"
          >
            <Maximize2 className="w-3.5 h-3.5" />
          </button>
        </div>
      ) : (
        /* Side-by-Side View */
        <div
          className={`grid grid-cols-1 md:grid-cols-2 gap-3 transition-all duration-200 ${
            size === 'compact' ? 'max-w-2xl mx-auto' : 'w-full'
          }`}
        >
          {/* Baseline / Pre-Demolition Card */}
          <div className="space-y-1">
            <div className="flex items-center justify-between text-xs font-mono text-muted">
              <span>{isDemolition ? 'Pre-Demolition Structure' : `Baseline: ${baselineTime}`}</span>
              <span className="font-semibold text-ink">
                {isDemolition ? 'Intact Structure' : `${baselineClearance.toFixed(1)}% cleared`}
              </span>
            </div>
            <div
              className={`relative rounded-lg overflow-hidden border border-line bg-canvas ${
                size === 'compact' ? 'max-h-[190px] aspect-video' : 'aspect-video'
              }`}
            >
              {baselineUrl ? (
                <img
                  src={baselineUrl}
                  alt="Pre-demolition frame"
                  className="w-full h-full object-cover"
                />
              ) : (
                <div className="w-full h-full flex items-center justify-center text-xs text-muted">
                  No pre-demolition image
                </div>
              )}
              {baselineUrl && (
                <button
                  onClick={() =>
                    setLightboxImage({
                      src: baselineUrl,
                      title: isDemolition ? 'Pre-Demolition Structure' : `Baseline Frame - ${baselineTime}`,
                      meta: isDemolition ? 'Original Standing Building' : `Anchor: ${baselineClearance.toFixed(1)}%`,
                    })
                  }
                  className="absolute bottom-2 right-2 bg-black/60 hover:bg-black/80 text-white p-1 rounded"
                  title="Inspect frame"
                >
                  <Maximize2 className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>

          {/* Current Milestone Card */}
          <div className="space-y-1">
            <div className="flex items-center justify-between text-xs font-mono text-muted">
              <span>{isDemolition ? `Demolition: ${currentTime}` : `Milestone: ${currentTime}`}</span>
              <span className="font-semibold text-accent">{currentClearance.toFixed(1)}% cleared</span>
            </div>
            <div
              className={`relative rounded-lg overflow-hidden border border-line bg-canvas ${
                size === 'compact' ? 'max-h-[190px] aspect-video' : 'aspect-video'
              }`}
            >
              {currentUrl ? (
                <img
                  src={currentUrl}
                  alt="Current milestone frame"
                  className="w-full h-full object-cover"
                />
              ) : (
                <div className="w-full h-full flex items-center justify-center text-xs text-muted">
                  No current milestone image
                </div>
              )}
              {currentUrl && (
                <button
                  onClick={() =>
                    setLightboxImage({
                      src: currentUrl,
                      title: `${isDemolition ? 'Demolition Progress' : 'Current Milestone'} - ${currentTime}`,
                      meta: `Clearance: ${currentClearance.toFixed(1)}% | Scraping: ${scrapingPct.toFixed(1)}%`,
                    })
                  }
                  className="absolute bottom-2 right-2 bg-black/60 hover:bg-black/80 text-white p-1 rounded"
                  title="Inspect milestone frame"
                >
                  <Maximize2 className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Lightbox for full native resolution inspection */}
      {lightboxImage && (
        <ImageLightboxModal
          isOpen={!!lightboxImage}
          onClose={() => setLightboxImage(null)}
          imageSrc={lightboxImage.src}
          title={lightboxImage.title}
          meta={lightboxImage.meta}
        />
      )}
    </section>
  );
}

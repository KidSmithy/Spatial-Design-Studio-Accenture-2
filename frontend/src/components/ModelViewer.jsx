import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { Box } from 'lucide-react';
import { SPIDLE_STAGES, nearestSpidleStage } from '../constants/spidleStages';

// Which model to show for a site and week. Models live in the media bucket, served by the backend under /media.
// - Cambridge has one model per dashboard week.
// - Spidle has 8 stage models dated from the video, not one per week, so the stage closest to the week's date
//   is shown, with a caption saying which date the model is from. Its removed parts are many stacked
//   see-through faces that hide the standing building at the files' own opacity (0.35), so it is lowered.
const SITE_MODELS = {
  cambridge: ({ week }) => ({ url: `/media/models/cambridge/v3/week${week}.glb` }),
  spidle: ({ date }) => {
    const stage = SPIDLE_STAGES.find((s) => s.stage === nearestSpidleStage(date)) || SPIDLE_STAGES[0];
    return {
      url: stage.url,
      caption: `Model from approx. ${stage.date}`,
      chip: `Estimated demolished: ${stage.percent}%`,
      removedOpacity: 0.12,
    };
  },
};

// Objects inside a model are found by the end of their name.
const PARTS = [
  { key: 'remaining', label: 'Standing', swatch: '#9a4a3a' },
  { key: 'removed', label: 'Removed', swatch: 'rgba(217,20,20,0.45)' },
  { key: 'rubble', label: 'Rubble', swatch: '#9e9485' },
];

/**
 * Rotatable 3D model of the building for one week: the part still standing, the part removed
 * (transparent red) and, where modelled, the rubble.
 */
export default function ModelViewer({ zone, week, date }) {
  const mountRef = useRef(null);
  const three = useRef(null);
  const [status, setStatus] = useState('loading');
  const [present, setPresent] = useState({});
  const [shown, setShown] = useState({ remaining: true, removed: true, rubble: true });

  // Scene, camera and renderer are created once and reused across weeks, so the view angle is kept.
  useEffect(() => {
    const mount = mountRef.current;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 1.6));
    const sun = new THREE.DirectionalLight(0xffffff, 1.8);
    sun.position.set(60, 90, 40);
    scene.add(sun);
    const camera = new THREE.PerspectiveCamera(40, 1, 0.5, 5000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI / 2 - 0.02;
    mount.appendChild(renderer.domElement);

    const resize = () => {
      const w = mount.clientWidth;
      const h = mount.clientHeight;
      renderer.setSize(w, h);
      camera.aspect = w / Math.max(1, h);
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(mount);
    resize();

    let raf = 0;
    const tick = () => {
      controls.update();
      renderer.render(scene, camera);
      raf = requestAnimationFrame(tick);
    };
    tick();

    three.current = { renderer, scene, camera, controls, model: null, framedZone: null };
    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
      mount.removeChild(renderer.domElement);
      three.current = null;
    };
  }, []);

  const model = SITE_MODELS[zone] ? SITE_MODELS[zone]({ week, date }) : null;
  const modelUrl = model?.url;
  const removedOpacity = model?.removedOpacity;

  // Load the model for the selected site and week.
  useEffect(() => {
    const t = three.current;
    if (!t || !model || !week) return undefined;
    let cancelled = false;
    setStatus('loading');
    new GLTFLoader().load(
      modelUrl,
      (gltf) => {
        if (cancelled || !three.current) return;
        if (t.model) t.scene.remove(t.model);
        t.model = gltf.scene;
        t.scene.add(gltf.scene);
        const found = {};
        gltf.scene.traverse((o) => {
          const part = PARTS.find((p) => o.name && o.name.endsWith(`_${p.key}`));
          if (part) found[part.key] = true;
          // Only the removed parts use a see-through material
          if (removedOpacity && o.isMesh) {
            for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
              if (m.transparent) m.opacity = removedOpacity;
            }
          }
        });
        setPresent(found);
        // Frame the camera once per site, so switching weeks does not move the view.
        if (t.framedZone !== zone) {
          const box = new THREE.Box3().setFromObject(gltf.scene);
          const centre = box.getCenter(new THREE.Vector3());
          const radius = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 10);
          t.controls.target.copy(centre);
          t.camera.position.set(centre.x + radius * 1.3, centre.y + radius * 0.9, centre.z + radius * 1.3);
          t.camera.near = radius / 100;
          t.camera.far = radius * 50;
          t.camera.updateProjectionMatrix();
          t.framedZone = zone;
        }
        setStatus('ready');
      },
      undefined,
      () => {
        if (!cancelled) setStatus('missing');
      }
    );
    return () => {
      cancelled = true;
    };
  }, [zone, week, modelUrl, removedOpacity]);

  // Show or hide each part.
  useEffect(() => {
    const t = three.current;
    if (!t?.model) return;
    t.model.traverse((o) => {
      const part = PARTS.find((p) => o.name && o.name.endsWith(`_${p.key}`));
      if (part) o.visible = shown[part.key];
    });
  }, [shown, present, status]);

  return (
    <section aria-label="3D model of this week" className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Box className="w-4 h-4 text-accent" />
          <h3 className="text-xs font-mono font-semibold text-ink uppercase tracking-wider">
            3D Model (Week {week})
          </h3>
        </div>
        <div className="flex items-center gap-1.5">
          {PARTS.filter((p) => present[p.key]).map((p) => (
            <button
              key={p.key}
              type="button"
              aria-pressed={shown[p.key]}
              onClick={() => setShown((s) => ({ ...s, [p.key]: !s[p.key] }))}
              className={`flex items-center gap-1.5 px-2 py-1 rounded border text-[11px] font-mono transition ${
                shown[p.key] ? 'border-line text-ink bg-canvas' : 'border-line/50 text-muted opacity-60'
              }`}
            >
              <span className="w-2.5 h-2.5 rounded-sm" style={{ background: p.swatch }} />
              {p.label}
            </button>
          ))}
        </div>
      </div>
      <div className="relative rounded-lg border border-line bg-canvas/60 overflow-hidden h-[380px]">
        <div ref={mountRef} className="absolute inset-0" />
        {model?.caption && (
          <span className="absolute top-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
            {model.caption}
          </span>
        )}
        {model?.chip && (
          <span className="absolute top-2 right-2 bg-accent/90 text-white text-[10px] font-mono px-2 py-0.5 rounded font-bold pointer-events-none">
            {model.chip}
          </span>
        )}
        {status !== 'ready' && (
          <div className="absolute inset-0 flex items-center justify-center text-xs font-mono text-muted pointer-events-none">
            {status === 'loading' ? 'Loading model…' : 'No 3D model is stored for this week.'}
          </div>
        )}
      </div>
      <p className="text-[11px] font-mono text-muted">
        Drag to rotate, scroll to zoom. The model is fitted to the video; hidden sides and rubble volumes are estimates.
      </p>
    </section>
  );
}

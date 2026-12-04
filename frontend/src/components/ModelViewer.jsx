import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { Box } from 'lucide-react';
import {
  SPIDLE_STAGES,
  SPIDLE_WEEK_MODELS,
  nearestSpidleStage,
  spidleClearedAfterLastStage,
  spidleWeekModelUrl,
} from '../constants/spidleStages';

// Which model to show for a site and week. Models live in the media bucket, served by the backend under /media.
// - Cambridge has one model per dashboard week.
// - Spidle has 8 stage models dated from the video, not one per week, so the stage closest to the week's date
//   is shown, with a caption saying which date the model is from. Its removed parts are many stacked
//   see-through faces that hide the standing building at the files' own opacity (0.35), so it is lowered.
//   The last stage is 93% demolished. Later weeks measured at 100% reuse that model with its standing
//   part drawn as removed, because no model of the cleared site exists.
//   Weeks 1 to 4 load their own file: the same stage model with photoreal surfaces and the week's rubble.
const SITE_MODELS = {
  cambridge: ({ week }) => ({ url: `/media/models/cambridge/v6/week${week}.glb` }),
  spidle: ({ week, date, clearedPercent }) => {
    const stage = SPIDLE_STAGES.find((s) => s.stage === nearestSpidleStage(date)) || SPIDLE_STAGES[0];
    const weekModel = SPIDLE_WEEK_MODELS[week];
    if (spidleClearedAfterLastStage(date, clearedPercent)) {
      return {
        url: stage.url,
        caption: `Fully demolished by this week. Last model: approx. ${stage.date}`,
        chip: 'Measured demolished: 100%',
        removedOpacity: 0.12,
        allRemoved: true,
      };
    }
    return {
      url: weekModel ? spidleWeekModelUrl(week) : stage.url,
      caption: `Model from approx. ${stage.date}`,
      chip: `Estimated demolished: ${stage.percent}%`,
      note: weekModel?.rubbleNote,
      removedOpacity: 0.12,
    };
  },
};

// The last view angle per site. The viewer is rebuilt each time the page loads another week,
// so the angle is kept here and put back, instead of jumping to the default view.
const savedViews = {};

// Objects inside a model are found by the end of their name.
const PARTS = [
  { key: 'remaining', label: 'Standing', swatch: '#9a4a3a' },
  { key: 'removed', label: 'Removed', swatch: 'rgba(217,20,20,0.45)' },
  { key: 'rubble', label: 'Rubble', swatch: '#9e9485' },
];

// Point the camera at the model from the front-right, at the distance where the whole model fits the
// viewer with a small margin, and centred in the frame. A fixed distance cut off models whose corner
// points at the camera (Spidle). The fit uses a sample of the model's own points, not its bounding box,
// because the buildings are L-shaped and the box has empty corners.
function frameModel(camera, controls, object) {
  object.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(object);
  const points = [];
  object.traverse((o) => {
    const position = o.isMesh && o.geometry?.attributes?.position;
    if (!position) return;
    const step = Math.max(1, Math.floor(position.count / 3000));
    for (let i = 0; i < position.count; i += step) {
      points.push(new THREE.Vector3().fromBufferAttribute(position, i).applyMatrix4(o.matrixWorld));
    }
  });
  if (!points.length) return;
  const toCamera = new THREE.Vector3(1.3, 0.9, 1.3).normalize();
  const forward = toCamera.clone().negate();
  const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
  const up = new THREE.Vector3().crossVectors(right, forward);
  const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const tanH = tanV * camera.aspect;
  const target = box.getCenter(new THREE.Vector3());
  let distance = 0;
  // First pass finds the distance, then the target is moved to the middle of what is seen; second pass refits.
  for (let pass = 0; pass < 2; pass += 1) {
    const seen = points.map((c) => {
      const v = c.clone().sub(target);
      return { x: v.dot(right), y: v.dot(up), z: v.dot(forward) };
    });
    distance = seen.reduce((d, p) => Math.max(d, Math.max(Math.abs(p.x) / tanH, Math.abs(p.y) / tanV) - p.z), 0);
    if (pass === 0) {
      let [minX, maxX, minY, maxY] = [Infinity, -Infinity, Infinity, -Infinity];
      for (const p of seen) {
        const x = p.x / (distance + p.z);
        const y = p.y / (distance + p.z);
        minX = Math.min(minX, x);
        maxX = Math.max(maxX, x);
        minY = Math.min(minY, y);
        maxY = Math.max(maxY, y);
      }
      target.addScaledVector(right, ((minX + maxX) / 2) * distance);
      target.addScaledVector(up, ((minY + maxY) / 2) * distance);
    }
  }
  distance *= 1.15;
  const radius = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 10);
  controls.target.copy(target);
  camera.position.copy(target).addScaledVector(toCamera, distance);
  camera.near = radius / 100;
  camera.far = (distance + radius) * 20;
  camera.updateProjectionMatrix();
}

// Draw the standing part of a model as removed: same see-through material, and counted as a removed part.
function markAllRemoved(object) {
  let ghost = null;
  object.traverse((o) => {
    if (ghost || !o.isMesh) return;
    ghost = (Array.isArray(o.material) ? o.material : [o.material]).find((m) => m.transparent) || null;
  });
  if (!ghost) return;
  object.traverse((o) => {
    if (!o.name || !o.name.endsWith('_remaining')) return;
    o.traverse((child) => {
      if (child.isMesh) child.material = ghost;
    });
    o.name = `${o.name}_removed`;
  });
}

/**
 * Rotatable 3D model of the building for one week: the part still standing, the part removed
 * (transparent red) and, where modelled, the rubble.
 */
export default function ModelViewer({ zone, week, date, clearedPercent }) {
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
    // Lighting for textured (PBR) models: soft light from all around, a sun that casts soft shadows,
    // and tone mapping that keeps material colours true.
    renderer.toneMapping = THREE.NeutralToneMapping;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    const scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(renderer);
    scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environmentIntensity = 0.55;
    pmrem.dispose();
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 0.7));
    const sun = new THREE.DirectionalLight(0xfff4e0, 2.4);
    sun.position.set(60, 90, 40);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.06;
    scene.add(sun, sun.target);
    const camera = new THREE.PerspectiveCamera(40, 1, 0.5, 5000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI / 2 - 0.02;
    controls.addEventListener('change', () => {
      const zoneShown = three.current?.framedZone;
      if (!zoneShown) return;
      savedViews[zoneShown] = { position: camera.position.clone(), target: controls.target.clone() };
    });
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

    three.current = { renderer, scene, camera, controls, sun, model: null, framedZone: null };
    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
      mount.removeChild(renderer.domElement);
      three.current = null;
    };
  }, []);

  const model = SITE_MODELS[zone] ? SITE_MODELS[zone]({ week, date, clearedPercent }) : null;
  const modelUrl = model?.url;
  const removedOpacity = model?.removedOpacity;
  const allRemoved = Boolean(model?.allRemoved);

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
        if (allRemoved) markAllRemoved(gltf.scene);
        const found = {};
        gltf.scene.traverse((o) => {
          const part = PARTS.find((p) => o.name && o.name.endsWith(`_${p.key}`));
          if (part) found[part.key] = true;
          if (o.isMesh) {
            const seeThrough = (Array.isArray(o.material) ? o.material : [o.material]).some((m) => m.transparent);
            o.castShadow = !seeThrough;
            o.receiveShadow = true;
          }
          // Only the removed parts use a see-through material
          if (removedOpacity && o.isMesh) {
            for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
              if (m.transparent) m.opacity = removedOpacity;
            }
          }
        });
        setPresent(found);
        // Fit the sun's shadow area to this model.
        const bounds = new THREE.Box3().setFromObject(gltf.scene);
        const centre = bounds.getCenter(new THREE.Vector3());
        const reach = Math.max(bounds.getSize(new THREE.Vector3()).length() / 2, 10);
        t.sun.target.position.copy(centre);
        t.sun.position.copy(centre).add(new THREE.Vector3(60, 90, 40).normalize().multiplyScalar(reach * 2));
        Object.assign(t.sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 0.5, far: reach * 4 });
        t.sun.shadow.camera.updateProjectionMatrix();
        // Frame the camera once per site, or put back the angle last used for it, so switching weeks does not move the view.
        if (t.framedZone !== zone) {
          const saved = savedViews[zone];
          frameModel(t.camera, t.controls, gltf.scene);
          if (saved) {
            t.camera.position.copy(saved.position);
            t.controls.target.copy(saved.target);
          }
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
  }, [zone, week, modelUrl, removedOpacity, allRemoved]);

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
        {model?.note && (
          <span className="absolute bottom-2 left-2 bg-ink/80 text-white text-[10px] font-mono px-2 py-0.5 rounded pointer-events-none">
            {model.note}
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

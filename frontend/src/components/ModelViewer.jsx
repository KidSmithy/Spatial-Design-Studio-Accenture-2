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
  // One Blender earthworks model per dashboard week (M01..M11), exported by scripts/export_huntington_glb.py.
  // Optical estimate with no LiDAR, so the volumes carry the ±11.5% lab error stated in the Blender README.
  huntington: ({ week, date }) => ({
    url: `/media/models/huntington/week${week}.glb`,
    caption: `Blender model M${String(week).padStart(2, '0')}${date ? ` · ${date}` : ''}`,
    chip: 'Optical estimate, no LiDAR',
  }),
  // Zone 1 (civil) dual-camera stereo earthworks models (W01..W09), built live via Blender MCP
  // on the #5 SAM 2.1 + Hybrid evolving AI boundary.
  civil: ({ week, date }) => ({
    url: `/media/models/civil/week${week}.glb`,
    caption: `Blender model W${String(week).padStart(2, '0')}${date ? ` · ${date}` : ''}`,
    chip: 'Dual-cam optical estimate, no LiDAR',
  }),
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

// The last view angle per site. The viewer is rebuilt each time the page loads another week,
// so the angle is kept here and put back, instead of jumping to the default view.
const savedViews = {};

// Objects inside a model are found by the end of their name.
const DEMOLITION_PARTS = [
  { key: 'remaining', label: 'Standing', swatch: '#9a4a3a', test: (n) => n.endsWith('_remaining') },
  { key: 'removed', label: 'Removed', swatch: 'rgba(217,20,20,0.45)', test: (n) => n.endsWith('_removed') },
  { key: 'rubble', label: 'Rubble', swatch: '#9e9485', test: (n) => n.endsWith('_rubble') },
];

// Huntington is earthworks, not demolition: the Blender object names (see scripts/export_huntington_glb.py)
// are matched by prefix. Cut and fill are the translucent weekly volumes.
const HUNTINGTON_PARTS = [
  { key: 'terrain', label: 'Terrain', swatch: '#b8864b', test: (n) => n.startsWith('MoGe2_Terrain') },
  { key: 'walls', label: 'Shoring', swatch: '#6e737b', test: (n) => n.startsWith('Wall_') },
  { key: 'cut', label: 'Weekly cut', swatch: 'rgba(235,30,20,0.55)', test: (n) => n.startsWith('Weekly_Cut') },
  { key: 'fill', label: 'Weekly fill', swatch: 'rgba(25,210,85,0.55)', test: (n) => n.startsWith('Weekly_Fill') },
];

const CIVIL_PARTS = [
  { key: 'terrain', label: 'Terrain', swatch: '#b8864b', test: (n) => n.startsWith('MoGe2_Terrain') },
  { key: 'rim', label: 'Active AI Rim', swatch: '#e5be46', test: (n) => n.startsWith('Datum_Curb_PitRim') },
  { key: 'cut', label: 'Weekly cut', swatch: 'rgba(235,30,20,0.55)', test: (n) => n.startsWith('Weekly_Cut') },
  { key: 'fill', label: 'Weekly fill', swatch: 'rgba(25,210,85,0.55)', test: (n) => n.startsWith('Weekly_Fill') },
];

const PARTS_BY_SITE = { huntington: HUNTINGTON_PARTS, civil: CIVIL_PARTS };
const partOf = (parts, o) => (o.name ? parts.find((p) => p.test(o.name)) : undefined);

// Signed-tetrahedron volume (m³) directly from a Three.js BufferGeometry in world space
function meshSignedVolume(mesh) {
  const geom = mesh.geometry;
  const pos = geom?.attributes?.position;
  if (!pos || pos.count < 3) return 0;
  mesh.updateWorldMatrix(true, false);
  const mat = mesh.matrixWorld;
  const v0 = new THREE.Vector3();
  const v1 = new THREE.Vector3();
  const v2 = new THREE.Vector3();
  const cross = new THREE.Vector3();
  const idx = geom.index;
  let sum = 0;
  if (idx) {
    for (let i = 0; i < idx.count; i += 3) {
      v0.fromBufferAttribute(pos, idx.getX(i)).applyMatrix4(mat);
      v1.fromBufferAttribute(pos, idx.getX(i + 1)).applyMatrix4(mat);
      v2.fromBufferAttribute(pos, idx.getX(i + 2)).applyMatrix4(mat);
      cross.crossVectors(v1, v2);
      sum += v0.dot(cross);
    }
  } else {
    for (let i = 0; i < pos.count; i += 3) {
      v0.fromBufferAttribute(pos, i).applyMatrix4(mat);
      v1.fromBufferAttribute(pos, i + 1).applyMatrix4(mat);
      v2.fromBufferAttribute(pos, i + 2).applyMatrix4(mat);
      cross.crossVectors(v1, v2);
      sum += v0.dot(cross);
    }
  }
  return Math.abs(sum) / 6;
}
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

/**
 * Rotatable 3D model of the building for one week: the part still standing, the part removed
 * (transparent red) and, where modelled, the rubble.
 */
export default function ModelViewer({ zone, week, date }) {
  const mountRef = useRef(null);
  const three = useRef(null);
  const [status, setStatus] = useState('loading');
  const [present, setPresent] = useState({});
  const [meshVolumes, setMeshVolumes] = useState(null);
  const [shown, setShown] = useState(zone === 'huntington' || zone === 'civil' ? { cut: false } : {}); // Earthworks weekly cut starts hidden
  const parts = PARTS_BY_SITE[zone] || DEMOLITION_PARTS;
  const isShown = (key) => shown[key] !== false;

  useEffect(() => {
    setShown(zone === 'huntington' || zone === 'civil' ? { cut: false } : {});
  }, [zone]);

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
        const vols = { remaining: 0, removed: 0, rubble: 0 };
        gltf.scene.updateMatrixWorld(true);
        gltf.scene.traverse((o) => {
          const part = partOf(parts, o);
          if (part) found[part.key] = true;
          if (o.isMesh) {
            if (zone === 'cambridge' || zone === 'spidle') {
              const owner = part || partOf(parts, o.parent || {});
              if (owner && owner.key in vols) {
                vols[owner.key] += meshSignedVolume(o);
              }
            }
            const mats = Array.isArray(o.material) ? o.material : [o.material];
            // Only the removed parts use a see-through material
            if (removedOpacity) {
              for (const m of mats) {
                if (m.transparent) m.opacity = removedOpacity;
              }
            }
            // Recolor Huntington's outer cutaway skirt, shoring walls, and datum curb for cleaner contrast
            if (zone === 'huntington') {
              const objName = o.name || o.parent?.name || '';
              for (const m of mats) {
                const tint =
                  m.name === 'Mat_Geological_Cutaway_Skirt' || m.name === 'Mat_RetainingWall_Concrete' || objName.startsWith('Wall_')
                    ? '#6e737b'
                    : m.name === 'Mat_Datum_Curb' || objName.startsWith('Datum_Curb')
                      ? '#4f545c'
                      : null;
                if (tint && m.color) m.color.set(tint);
              }
            }
          }
        });
        setPresent(found);
        if ((zone === 'cambridge' || zone === 'spidle') && vols.remaining + vols.removed > 0) {
          const total = vols.remaining + vols.removed;
          setMeshVolumes({
            pct: Math.round((1000 * vols.removed) / total) / 10,
            remaining: Math.round(vols.remaining),
            removed: Math.round(vols.removed),
            rubble: Math.round(vols.rubble),
          });
        } else {
          setMeshVolumes(null);
        }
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
  }, [zone, week, modelUrl, removedOpacity]);

  // Show or hide each part.
  useEffect(() => {
    const t = three.current;
    if (!t?.model) return;
    t.model.traverse((o) => {
      const part = partOf(parts, o);
      if (part) o.visible = isShown(part.key);
    });
  }, [shown, present, status, parts]);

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
          {parts.filter((p) => present[p.key]).map((p) => (
            <button
              key={p.key}
              type="button"
              aria-pressed={isShown(p.key)}
              onClick={() => setShown((s) => ({ ...s, [p.key]: !isShown(p.key) }))}
              className={`flex items-center gap-1.5 px-2 py-1 rounded border text-[11px] font-mono transition ${
                isShown(p.key) ? 'border-line text-ink bg-canvas' : 'border-line/50 text-muted opacity-60'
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
        {status === 'ready' && meshVolumes && (
          <span className="absolute bottom-2 left-2 bg-ink/85 text-white text-[10px] font-mono px-2.5 py-1 rounded pointer-events-none">
            Three.js Mesh: <b>{meshVolumes.pct}% demolished</b> · Standing {meshVolumes.remaining.toLocaleString()} m³ · Removed {meshVolumes.removed.toLocaleString()} m³
            {meshVolumes.rubble > 0 ? ` · Rubble ${meshVolumes.rubble.toLocaleString()} m³` : ''}
          </span>
        )}
        {status !== 'ready' && (
          <div className="absolute inset-0 flex items-center justify-center text-xs font-mono text-muted pointer-events-none">
            {status === 'loading' ? 'Loading model…' : 'No 3D model is stored for this week.'}
          </div>
        )}
      </div>
      <p className="text-[11px] font-mono text-muted">
        {zone === 'huntington'
          ? 'Drag to rotate, scroll to zoom. Optical earthworks model (MoGe-2 depth, wall-toe anchored); volumes are estimates within the stated confidence band.'
          : zone === 'civil'
            ? 'Drag to rotate, scroll to zoom. Dual-camera stereo optical earthworks model (MoGe-2 + SAM 2.1 Hybrid AI rim, ±2.2% scale IQR); volumes are estimates within the stated confidence band.'
            : 'Drag to rotate, scroll to zoom. The model is fitted to the video; hidden sides and rubble volumes are estimates.'}
      </p>
    </section>
  );
}

import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { Box, Scissors, ArrowLeftRight, RotateCcw } from 'lucide-react';
import { computeSlabThicknessStats, buildDepthArrowBar, disposeDepthArrowBar } from '../utils/depthArrowBar';
import {
  createClippingController,
  updateClippingPlane,
  disposeClippingController,
  attachWeeklyLayers,
  detachWeeklyLayers,
} from '../utils/clippingSection';
import {
  loadZoneStrataPack,
  buildWeeklyLayerStack,
  buildMonthlyCutStack,
  buildMonthlyFillStack,
  extractCutawayTexture,
} from '../utils/weeklyLayers';
import { resolveBackendUrl } from '../api';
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
  cambridge: ({ week }) => ({ url: resolveBackendUrl(`/media/models/cambridge/v6/week${week}.glb`) }),
  // One Blender earthworks model per dashboard week (M01..M11), v3 minimalist maquette GLBs.
  // Optical estimate with no LiDAR, so the volumes carry the ±11.5% lab error stated in the Blender README.
  huntington: ({ week, date }) => ({
    url: resolveBackendUrl(`/media/models/huntington/v8/week${week}.glb`),
    caption: `Blender model M${String(week).padStart(2, '0')}${date ? `, ${date}` : ''}`,
    chip: 'Optical estimate, no LiDAR',
  }),
  // Zone 1 (civil) dual-camera stereo earthworks models (W01..W09), v3 minimalist maquette GLBs
  // on the #5 SAM 2.1 + Hybrid evolving AI boundary.
  civil: ({ week, date }) => ({
    url: resolveBackendUrl(`/media/models/civil/v3/week${week}.glb`),
    caption: `Blender model W${String(week).padStart(2, '0')}${date ? `, ${date}` : ''}`,
  }),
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
const DEMOLITION_PARTS = [
  { key: 'remaining', label: 'Standing', swatch: '#9a4a3a', test: (n) => n.endsWith('_remaining') },
  { key: 'removed', label: 'Removed', swatch: 'rgba(217,20,20,0.45)', test: (n) => n.endsWith('_removed') },
  { key: 'rubble', label: 'Rubble', swatch: '#9e9485', test: (n) => n.endsWith('_rubble') },
];

// Huntington is earthworks, not demolition: the Blender object names (see scripts/export_huntington_glb.py)
// are matched by prefix. Cut and fill are the translucent weekly volumes.
const HUNTINGTON_PARTS = [
  { key: 'terrain', label: 'Terrain', swatch: '#b8864b', test: (n) => n.startsWith('MoGe2_Terrain') },
  { key: 'rim', label: 'Active AI Rim', swatch: '#e5be46', test: (n) => n.startsWith('Datum_Curb_PitRim') },
  { key: 'walls', label: 'Shoring', swatch: '#6e737b', test: (n) => n.startsWith('Wall_') },
  { key: 'cut', label: 'Monthly cut', swatch: 'rgba(235,30,20,0.55)', test: (n) => n.startsWith('Weekly_Cut') },
  { key: 'fill', label: 'Monthly fill', swatch: 'rgba(25,210,85,0.55)', test: (n) => n.startsWith('Weekly_Fill') },
];

const CIVIL_PARTS = [
  { key: 'terrain', label: 'Terrain', swatch: '#b8864b', test: (n) => n.startsWith('MoGe2_Terrain') },
  { key: 'rim', label: 'Active AI Rim', swatch: '#e5be46', test: (n) => n.startsWith('Datum_Curb_PitRim') },
  { key: 'cut', label: 'Monthly cut', swatch: 'rgba(235,30,20,0.55)', test: (n) => n.startsWith('Weekly_Cut') },
  { key: 'fill', label: 'Monthly fill', swatch: 'rgba(25,210,85,0.55)', test: (n) => n.startsWith('Weekly_Fill') },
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
 *
 * `stackOnly` is the Overview mode: the cumulative weekly excavation stack is shown on its own
 * (one block holding every week's layers), with the section cut, and without the per-week
 * Site / Weekly cut / Weekly fill views. The weekly layers and the section cut live only here;
 * the Insights week model shows the terrain, rim and shoring.
 */
export default function ModelViewer({ zone, week, date, clearedPercent, stackOnly = false, heightClass = 'h-[380px]' }) {
  const mountRef = useRef(null);
  const three = useRef(null);
  const [status, setStatus] = useState('loading');
  const [present, setPresent] = useState({});
  const [meshVolumes, setMeshVolumes] = useState(null);
  const [shown, setShown] = useState({});
  const [focusMode, setFocusMode] = useState('site'); // Earthworks exclusive focus: 'site' | 'cut' | 'fill'
  const [focusStats, setFocusStats] = useState(null);
  const [clipEnabled, setClipEnabled] = useState(false);
  const [clipAxis, setClipAxis] = useState('x'); // 'x' (E–W) | 'z' (N–S) | 'y' (Depth)
  const [clipFraction, setClipFraction] = useState(0.5);
  const [clipFlipped, setClipFlipped] = useState(false);
  const [clipStats, setClipStats] = useState(null);
  const [layersEnabled, setLayersEnabled] = useState(stackOnly);
  const [layerGrouping, setLayerGrouping] = useState('monthly'); // 'monthly' (Weeks 1-4, 5-8) | 'weekly'
  const [explodeFactor, setExplodeFactor] = useState(stackOnly ? 0 : 0.45);
  const [hiddenWeeks, setHiddenWeeks] = useState({});
  const [layerSummary, setLayerSummary] = useState([]);
  const [layersVersion, setLayersVersion] = useState(0);
  const [monthlyCutExplode, setMonthlyCutExplode] = useState(0);
  const [monthlyCutHidden, setMonthlyCutHidden] = useState({});
  const [monthlyCutSummary, setMonthlyCutSummary] = useState([]);
  const [monthlyCutInfo, setMonthlyCutInfo] = useState(null);
  const [monthlyCutVersion, setMonthlyCutVersion] = useState(0);
  const isEarthworks = zone === 'huntington' || zone === 'civil';
  const parts = PARTS_BY_SITE[zone] || DEMOLITION_PARTS;
  const isShown = (key) => shown[key] !== false;

  useEffect(() => {
    setShown({});
    setFocusMode('site');
    setFocusStats(null);
    setClipEnabled(false);
    setClipStats(null);
    setLayersEnabled(stackOnly);
    setExplodeFactor(stackOnly ? 0 : 0.45);
    setHiddenWeeks({});
    setLayerSummary([]);
    setMonthlyCutExplode(0);
    setMonthlyCutHidden({});
    setMonthlyCutSummary([]);
    setMonthlyCutInfo(null);
  }, [zone, stackOnly]);

  useEffect(() => {
    setHiddenWeeks({});
    setMonthlyCutExplode(0);
    setMonthlyCutHidden({});
  }, [week]);

  // Scene, camera and renderer are created once and reused across weeks, so the view angle is kept.
  useEffect(() => {
    const mount = mountRef.current;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, stencil: true });
    renderer.localClippingEnabled = true;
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

    three.current = {
      renderer,
      scene,
      camera,
      controls,
      sun,
      model: null,
      depthBar: null,
      clipController: null,
      layerStack: null,
      monthlyCutStack: null,
      framedZone: null,
    };
    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
      if (three.current?.depthBar) {
        scene.remove(three.current.depthBar);
        disposeDepthArrowBar(three.current.depthBar);
      }
      if (three.current?.clipController) {
        scene.remove(three.current.clipController.sectionGroup);
        disposeClippingController(three.current.clipController);
      }
      if (three.current?.layerStack) {
        scene.remove(three.current.layerStack.group);
        three.current.layerStack.dispose();
      }
      if (three.current?.monthlyCutStack) {
        scene.remove(three.current.monthlyCutStack.group);
        three.current.monthlyCutStack.dispose();
      }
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
        if (t.depthBar) {
          t.scene.remove(t.depthBar);
          disposeDepthArrowBar(t.depthBar);
          t.depthBar = null;
        }
        if (t.clipController) {
          t.scene.remove(t.clipController.sectionGroup);
          disposeClippingController(t.clipController);
          t.clipController = null;
        }
        if (t.layerStack) {
          t.scene.remove(t.layerStack.group);
          t.layerStack.dispose();
          t.layerStack = null;
        }
        if (t.monthlyCutStack) {
          t.scene.remove(t.monthlyCutStack.group);
          t.monthlyCutStack.dispose();
          t.monthlyCutStack = null;
        }
        t.model = gltf.scene;
        t.scene.add(gltf.scene);
        if (allRemoved) markAllRemoved(gltf.scene);
        const found = {};
        const vols = { remaining: 0, removed: 0, rubble: 0 };
        gltf.scene.updateMatrixWorld(true);
        gltf.scene.traverse((o) => {
          const part = partOf(parts, o);
          if (part) found[part.key] = true;
          if (o.isMesh) {
            const seeThrough = (Array.isArray(o.material) ? o.material : [o.material]).some((m) => m.transparent);
            o.castShadow = !seeThrough;
            o.receiveShadow = true;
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
            // Legacy v2 Huntington tint fallback only (v3 Mat_Maquette_* materials carry true video-frame colors)
            if (zone === 'huntington') {
              for (const m of mats) {
                const tint =
                  m.name === 'Mat_Geological_Cutaway_Skirt' || m.name === 'Mat_RetainingWall_Concrete'
                    ? '#6e737b'
                    : m.name === 'Mat_Datum_Curb'
                      ? '#4f545c'
                      : null;
                if (tint && m.color) m.color.set(tint);
              }
            }
          }
        });
        setPresent(found);
        if (isEarthworks && stackOnly) {
          const clipCtrl = createClippingController(gltf.scene);
          if (clipCtrl) {
            t.scene.add(clipCtrl.sectionGroup);
            t.clipController = clipCtrl;
          }
          setFocusMode((prev) => {
            if (prev === 'cut' && !found.cut) return 'site';
            if (prev === 'fill' && !found.fill) return 'site';
            return prev;
          });
        }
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
  }, [zone, week, modelUrl, removedOpacity, allRemoved, isEarthworks, stackOnly]);

  // Lazily load and build the true stacked Monthly Cut or Monthly Fill (Weeks 1–4, 5–8, etc.) in Insights focus mode.
  useEffect(() => {
    const t = three.current;
    const isMonthlyFocus = focusMode === 'cut' || focusMode === 'fill';
    const shouldBuild = isEarthworks && !stackOnly && status === 'ready' && week >= 2 && isMonthlyFocus;
    if (!t || !shouldBuild) {
      if (t?.monthlyCutStack) {
        t.scene.remove(t.monthlyCutStack.group);
        t.monthlyCutStack.dispose();
        t.monthlyCutStack = null;
        setMonthlyCutSummary([]);
        setMonthlyCutInfo(null);
        setMonthlyCutVersion((v) => v + 1);
      }
      return undefined;
    }

    let cancelled = false;
    setMonthlyCutExplode(0);
    setMonthlyCutHidden({});
    loadZoneStrataPack(zone)
      .then((pack) => {
        if (cancelled || !three.current || three.current !== t) return;
        if (t.monthlyCutStack) {
          t.scene.remove(t.monthlyCutStack.group);
          t.monthlyCutStack.dispose();
          t.monthlyCutStack = null;
        }
        const cutawayTexture = extractCutawayTexture(t.model);
        const stack =
          focusMode === 'fill'
            ? buildMonthlyFillStack(pack, week, { cutawayTexture })
            : buildMonthlyCutStack(pack, week, { cutawayTexture });
        stack.mode = focusMode;
        t.scene.add(stack.group);
        t.monthlyCutStack = stack;
        setMonthlyCutSummary(stack.summary);
        setMonthlyCutInfo(stack.monthInfo);
        setMonthlyCutVersion((v) => v + 1);
      })
      .catch(() => {
        if (!cancelled) {
          setMonthlyCutSummary([]);
          setMonthlyCutInfo(null);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [zone, week, isEarthworks, stackOnly, status, focusMode]);

  // Show or hide each part, and mount/dispose the Three.js 3D double-arrow depth bar in Earthworks Cut/Fill focus.
  useEffect(() => {
    const t = three.current;
    if (!t?.model) return;

    if (t.depthBar) {
      t.scene.remove(t.depthBar);
      disposeDepthArrowBar(t.depthBar);
      t.depthBar = null;
    }

    if (!isEarthworks) {
      t.model.traverse((o) => {
        const part = partOf(parts, o);
        if (part) o.visible = isShown(part.key);
      });
      setFocusStats(null);
      return;
    }

    const useMonthlyFillStack =
      focusMode === 'fill' && t.monthlyCutStack?.mode === 'fill' && t.monthlyCutStack.layers.length > 0;

    const fillMeshes = [];
    t.model.traverse((o) => {
      const n = o.name || '';
      const isCutObj = n.startsWith('Weekly_Cut');
      const isFillObj = n.startsWith('Weekly_Fill');

      if (focusMode === 'site') {
        if (isCutObj || isFillObj) {
          o.visible = false;
        } else {
          const part = partOf(parts, o);
          if (part) {
            o.visible = isShown(part.key);
          } else if (o.isMesh) {
            o.visible = true;
          }
        }
      } else if (focusMode === 'cut') {
        // Hide the GLB's single-week cut mesh and terrain; the true stacked Monthly Cut stack is rendered instead.
        if (o.isMesh) o.visible = false;
      } else if (focusMode === 'fill') {
        if (useMonthlyFillStack) {
          if (o.isMesh) o.visible = false;
        } else if (isFillObj) {
          o.visible = true;
          if (o.isMesh) fillMeshes.push(o);
        } else if (o.isMesh) {
          o.visible = false;
        }
      }
    });

    if ((focusMode === 'cut' || useMonthlyFillStack) && t.monthlyCutStack?.mode === focusMode) {
      // Compute true physical thickness while stacked flush (explode=0), then apply user's explode offset.
      const stacked = t.monthlyCutStack.setExplodeAndVisibility({
        enabled: true,
        explode: 0,
        hiddenWeeks: monthlyCutHidden,
      });
      const stats = stacked.visibleMeshes.length ? computeSlabThicknessStats(stacked.visibleMeshes) : null;
      if (monthlyCutExplode > 0.001) {
        t.monthlyCutStack.setExplodeAndVisibility({
          enabled: true,
          explode: monthlyCutExplode,
          hiddenWeeks: monthlyCutHidden,
        });
      }
      if (stats) {
        const info = t.monthlyCutStack.monthInfo;
        const isCut = focusMode === 'cut';
        const bar = buildDepthArrowBar(stats, {
          mode: focusMode,
          titleText: info
            ? `${isCut ? 'MONTHLY CUT DEPTH' : 'MONTHLY FILL HEIGHT'} (${info.shortLabel})`
            : isCut
              ? 'MONTHLY CUT DEPTH'
              : 'MONTHLY FILL HEIGHT',
        });
        if (bar) {
          t.scene.add(bar);
          t.depthBar = bar;
        }
        setFocusStats({
          mode: focusMode,
          label: info
            ? `${isCut ? 'Monthly Cut' : 'Monthly Fill'} (${info.label})`
            : isCut
              ? 'Monthly Cut'
              : 'Monthly Fill',
          volumeM3: stacked.visibleVolumeM3,
          minM: stats.minM,
          avgM: stats.avgM,
          maxM: stats.maxM,
        });
      } else {
        setFocusStats(null);
      }
    } else if (focusMode === 'fill' && fillMeshes.length) {
      if (t.monthlyCutStack) {
        t.monthlyCutStack.setExplodeAndVisibility({ enabled: false });
      }
      const stats = computeSlabThicknessStats(fillMeshes);
      const volM3 = Math.round(fillMeshes.reduce((acc, m) => acc + meshSignedVolume(m), 0));
      const bar = buildDepthArrowBar(stats, { mode: 'fill', titleText: 'MONTHLY FILL HEIGHT' });
      if (bar) {
        t.scene.add(bar);
        t.depthBar = bar;
      }
      setFocusStats(
        stats
          ? { mode: 'fill', label: 'Monthly Fill', volumeM3: volM3, minM: stats.minM, avgM: stats.avgM, maxM: stats.maxM }
          : null
      );
    } else {
      if (t.monthlyCutStack) {
        t.monthlyCutStack.setExplodeAndVisibility({ enabled: false });
      }
      setFocusStats(null);
    }
  }, [shown, focusMode, present, status, parts, isEarthworks, monthlyCutVersion, monthlyCutExplode, monthlyCutHidden]);

  // Lazily load and build zero-overlap cumulative monthly/weekly excavation layers when enabled.
  useEffect(() => {
    const t = three.current;
    const shouldBuild = stackOnly && isEarthworks && status === 'ready' && week >= 2 && layersEnabled;
    if (!t || !shouldBuild) {
      if (t?.layerStack) {
        detachWeeklyLayers(t.clipController);
        t.scene.remove(t.layerStack.group);
        t.layerStack.dispose();
        t.layerStack = null;
        setLayerSummary([]);
        setLayersVersion((v) => v + 1);
      }
      return undefined;
    }

    let cancelled = false;
    loadZoneStrataPack(zone)
      .then((pack) => {
        if (cancelled || !three.current || three.current !== t) return;
        if (t.layerStack) {
          detachWeeklyLayers(t.clipController);
          t.scene.remove(t.layerStack.group);
          t.layerStack.dispose();
          t.layerStack = null;
        }
        const stack = buildWeeklyLayerStack(pack, week, {
          cutawayTexture: t.clipController?.cutawayTexture || null,
          terrainBounds: t.clipController?.terrainBounds || null,
          grouping: layerGrouping,
        });
        t.scene.add(stack.group);
        t.layerStack = stack;
        if (t.clipController) {
          attachWeeklyLayers(t.clipController, stack);
        }
        setLayerSummary(stack.summary);
        setLayersVersion((v) => v + 1);
      })
      .catch(() => {
        if (!cancelled) setLayerSummary([]);
      });

    return () => {
      cancelled = true;
    };
  }, [zone, week, isEarthworks, status, layersEnabled, layerGrouping, stackOnly]);

  // Sync stacked/exploded weekly/monthly layers AND interactive Three.js clipping plane.
  useEffect(() => {
    const t = three.current;
    if (!t) return;

    const layersActive = stackOnly && isEarthworks && focusMode === 'site' && layersEnabled && status === 'ready' && week >= 2;
    if (t.layerStack) {
      t.layerStack.setExplodeAndVisibility({
        enabled: layersActive,
        explode: explodeFactor,
        hiddenWeeks,
      });
    }

    if (!t.clipController) {
      setClipStats(null);
      return;
    }
    const clipActive = stackOnly && isEarthworks && focusMode === 'site' && clipEnabled && status === 'ready';
    const stats = updateClippingPlane(t.clipController, {
      enabled: clipActive,
      axis: clipAxis,
      fraction: clipFraction,
      flipped: clipFlipped,
    });
    setClipStats(stats);
  }, [
    layersEnabled,
    explodeFactor,
    hiddenWeeks,
    layersVersion,
    clipEnabled,
    clipAxis,
    clipFraction,
    clipFlipped,
    focusMode,
    isEarthworks,
    status,
    week,
    shown,
    stackOnly,
  ]);

  return (
    <section aria-label={stackOnly ? 'Weekly excavation layers' : '3D model of this week'} className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {!stackOnly && (
          <div className="flex items-center gap-2">
            <Box className="w-4 h-4 text-accent" />
            <h3 className="text-sm font-bold text-ink">
              3D Model (Week {week})
            </h3>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1.5 ml-auto">
          {isEarthworks ? (
            <>
              {!stackOnly && (
                <>
                  <button
                    type="button"
                    aria-pressed={focusMode === 'site'}
                    onClick={() => setFocusMode('site')}
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-semibold transition ${
                      focusMode === 'site' ? 'border-accent text-ink bg-canvas' : 'border-line/50 text-muted opacity-70 hover:opacity-100'
                    }`}
                  >
                    <span className="w-2.5 h-2.5 rounded-sm" style={{ background: '#b8864b' }} />
                    Site
                  </button>
                  {(present.cut || (isEarthworks && week >= 2)) && (
                    <button
                      type="button"
                      aria-pressed={focusMode === 'cut'}
                      onClick={() => setFocusMode((m) => (m === 'cut' ? 'site' : 'cut'))}
                      className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-semibold transition ${
                        focusMode === 'cut' ? 'border-[#c85a32] text-ink bg-canvas' : 'border-line/50 text-muted opacity-70 hover:opacity-100'
                      }`}
                    >
                      <span className="w-2.5 h-2.5 rounded-sm" style={{ background: '#c85a32' }} />
                      Monthly cut
                    </button>
                  )}
                  {present.fill && (
                    <button
                      type="button"
                      aria-pressed={focusMode === 'fill'}
                      onClick={() => setFocusMode((m) => (m === 'fill' ? 'site' : 'fill'))}
                      className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-semibold transition ${
                        focusMode === 'fill' ? 'border-[#15803d] text-ink bg-canvas' : 'border-line/50 text-muted opacity-70 hover:opacity-100'
                      }`}
                    >
                      <span className="w-2.5 h-2.5 rounded-sm" style={{ background: '#15803d' }} />
                      Monthly fill
                    </button>
                  )}
                </>
              )}
              {/* Kept in the row while viewing cut/fill (faded) so the buttons don't shift */}
              {parts
                  .filter((p) => (p.key === 'walls' || p.key === 'rim' || p.key === 'deck') && present[p.key])
                  .map((p) => (
                    <button
                      key={p.key}
                      type="button"
                      aria-pressed={isShown(p.key)}
                      disabled={focusMode !== 'site'}
                      onClick={() => setShown((s) => ({ ...s, [p.key]: !isShown(p.key) }))}
                      className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-semibold transition disabled:opacity-30 disabled:cursor-not-allowed ${
                        isShown(p.key) ? 'border-line text-ink bg-canvas' : 'border-line/50 text-muted opacity-60'
                      }`}
                    >
                      <span className="w-2.5 h-2.5 rounded-sm" style={{ background: p.swatch }} />
                      {p.label}
                    </button>
                  ))}
              {stackOnly && focusMode === 'site' && (
                <button
                  type="button"
                  aria-pressed={clipEnabled}
                  onClick={() => setClipEnabled((v) => !v)}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-semibold transition ${
                    clipEnabled
                      ? 'border-accent text-accent bg-accent/10 font-semibold'
                      : 'border-line/60 text-muted hover:text-ink hover:border-line'
                  }`}
                >
                  <Scissors className="w-3 h-3" />
                  Section cut
                </button>
              )}
            </>
          ) : (
            parts.filter((p) => present[p.key]).map((p) => (
              <button
                key={p.key}
                type="button"
                aria-pressed={isShown(p.key)}
                onClick={() => setShown((s) => ({ ...s, [p.key]: !isShown(p.key) }))}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-semibold transition ${
                  isShown(p.key) ? 'border-line text-ink bg-canvas' : 'border-line/50 text-muted opacity-60'
                }`}
              >
                <span className="w-2.5 h-2.5 rounded-sm" style={{ background: p.swatch }} />
                {p.label}
              </button>
            ))
          )}
        </div>
      </div>
      <div className={`relative rounded-xl border border-line bg-canvas/60 overflow-hidden ${heightClass}`}>
        <div ref={mountRef} className="absolute inset-0" />
        {model?.caption && (
          <span className="absolute top-2 left-2 bg-ink/80 text-white text-xs px-2 py-0.5 rounded-full pointer-events-none">
            {model.caption}
          </span>
        )}
        {model?.chip && (
          <span className="absolute top-2 right-2 bg-accent/90 text-white text-xs px-2 py-0.5 rounded-full font-bold pointer-events-none">
            {model.chip}
          </span>
        )}
        {status === 'ready' && isEarthworks && focusMode === 'site' && clipEnabled && clipStats && (
          <span className="absolute bottom-2 left-2 bg-ink/85 text-white text-xs px-2.5 py-1 rounded-full pointer-events-none">
            {clipStats.axis === 'y' ? (
              <>
                Depth Slice: <b>{clipStats.coordM.toFixed(2)} m</b> · {clipStats.belowPct}% pit floor deeper · Max {clipStats.minElevM.toFixed(2)} m
              </>
            ) : (
              <>
                Section {clipStats.axis === 'x' ? 'E–W' : 'N–S'}:{' '}
                <b>
                  {clipStats.coordM >= 0 ? '+' : ''}
                  {clipStats.coordM.toFixed(1)} m
                </b>
                {clipStats.activeLayerCount > 0 ? ` · ${clipStats.activeLayerCount} wk layers` : ''}
                {clipStats.sampleCount > 0 ? (
                  <>
                    {' '}· Floor {clipStats.minElevM.toFixed(2)} m to {clipStats.maxElevM.toFixed(2)} m (Avg {clipStats.avgElevM.toFixed(2)} m) · Span {clipStats.spanM.toFixed(1)} m
                  </>
                ) : (
                  ' · Outside pit floor'
                )}
              </>
            )}
          </span>
        )}
        {status === 'ready' && isEarthworks && focusStats && (
          <span className="absolute bottom-2 left-2 bg-ink/85 text-white text-xs px-2.5 py-1 rounded-full pointer-events-none">
            {focusStats.label || (focusStats.mode === 'cut' ? 'Monthly Cut' : 'Monthly Fill')}: <b>{focusStats.volumeM3.toLocaleString()} m³</b>, Min {focusStats.minM.toFixed(2)} m, Avg {focusStats.avgM.toFixed(2)} m, Max {focusStats.maxM.toFixed(2)} m
          </span>
        )}
        {status === 'ready' && meshVolumes && (
          <span className="absolute bottom-2 left-2 bg-ink/85 text-white text-xs px-2.5 py-1 rounded-full pointer-events-none">
            Three.js Mesh: <b>{meshVolumes.pct}% demolished</b>, Standing {meshVolumes.remaining.toLocaleString()} m³, Removed {meshVolumes.removed.toLocaleString()} m³
            {meshVolumes.rubble > 0 ? `, Rubble ${meshVolumes.rubble.toLocaleString()} m³` : ''}
          </span>
        )}
        {model?.note && (
          <span className="absolute bottom-9 left-2 bg-ink/80 text-white text-xs px-2 py-0.5 rounded-full pointer-events-none">
            {model.note}
          </span>
        )}
        {status !== 'ready' && (
          <div className="absolute inset-0 flex items-center justify-center text-xs text-muted pointer-events-none">
            {status === 'loading' ? 'Loading model…' : 'No 3D model is stored for this week.'}
          </div>
        )}
      </div>
      {!stackOnly && isEarthworks && (focusMode === 'cut' || focusMode === 'fill') && monthlyCutSummary.length > 0 && (
        <div
          aria-label={focusMode === 'cut' ? 'Monthly cut stack controls' : 'Monthly fill stack controls'}
          className="space-y-2 rounded-xl border border-line bg-canvas/80 px-3 py-2 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <span className="text-muted font-semibold">
              {monthlyCutInfo
                ? `${monthlyCutInfo.label} stacked ${focusMode === 'cut' ? 'cut' : 'fill'} slabs`
                : `Monthly ${focusMode === 'cut' ? 'cut' : 'fill'} stacked slabs`}
            </span>
            <div className="flex flex-1 min-w-[200px] items-center gap-2">
              <span className="text-muted font-semibold">Explode</span>
              <input
                type="range"
                aria-label="Explode monthly cut weekly slabs"
                min={0}
                max={1}
                step={0.01}
                value={monthlyCutExplode}
                onChange={(e) => setMonthlyCutExplode(parseFloat(e.target.value))}
                className="flex-1 min-w-[100px] accent-accent cursor-pointer"
              />
              <span className="w-16 text-right text-ink tabular-nums">
                {monthlyCutExplode <= 0.01 ? 'Stacked' : `${Math.round(monthlyCutExplode * 100)}%`}
              </span>
              <div className="inline-flex rounded-full border border-line bg-panel p-0.5">
                <button
                  type="button"
                  onClick={() => setMonthlyCutExplode(0)}
                  className={`px-2.5 py-1 rounded-full text-xs transition ${
                    monthlyCutExplode <= 0.01 ? 'bg-accent text-white font-semibold' : 'text-muted hover:text-ink'
                  }`}
                >
                  Stack
                </button>
                <button
                  type="button"
                  onClick={() => setMonthlyCutExplode(0.55)}
                  className={`px-2.5 py-1 rounded-full text-xs transition ${
                    monthlyCutExplode > 0.01 ? 'bg-accent text-white font-semibold' : 'text-muted hover:text-ink'
                  }`}
                >
                  Explode
                </button>
              </div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-line/60">
            <span className="text-xs text-muted mr-1">Weeks in month:</span>
            {monthlyCutSummary.map((l) => {
              const itemKey = l.key || l.week;
              const visible = !monthlyCutHidden[itemKey];
              return (
                <button
                  key={itemKey}
                  type="button"
                  aria-pressed={visible}
                  title={`${l.code}${l.date ? ` (${l.date})` : ''} — ${l.volumeM3.toLocaleString()} m³ removed`}
                  onClick={() =>
                    setMonthlyCutHidden((prev) => ({
                      ...prev,
                      [itemKey]: !prev[itemKey],
                    }))
                  }
                  className={`px-2.5 py-0.5 rounded-full border text-xs transition ${
                    visible
                      ? 'border-line text-ink bg-panel font-semibold hover:border-accent/60'
                      : 'border-line/40 text-muted bg-canvas opacity-50 line-through'
                  }`}
                >
                  {l.code} ({l.volumeM3.toLocaleString()} m³)
                </button>
              );
            })}
            {Object.values(monthlyCutHidden).some(Boolean) && (
              <button
                type="button"
                onClick={() => setMonthlyCutHidden({})}
                className="px-2.5 py-0.5 rounded-full border border-line/60 text-xs text-accent hover:bg-accent/10 transition"
              >
                Show all
              </button>
            )}
          </div>
        </div>
      )}
      {stackOnly && isEarthworks && focusMode === 'site' && layersEnabled && week >= 2 && (
        <div
          aria-label="Excavation layers controls"
          className="space-y-2 rounded-xl border border-line bg-canvas/80 px-3 py-2 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-1 min-w-[200px] items-center gap-2">
              <span className="text-muted font-semibold">
                Explode
              </span>
              <input
                type="range"
                aria-label="Explode excavation layers"
                min={0}
                max={1}
                step={0.01}
                value={explodeFactor}
                onChange={(e) => setExplodeFactor(parseFloat(e.target.value))}
                className="flex-1 min-w-[100px] accent-accent cursor-pointer"
              />
              <span className="w-16 text-right text-ink tabular-nums">
                {explodeFactor <= 0.01 ? 'Stacked' : `${Math.round(explodeFactor * 100)}%`}
              </span>
              <div className="inline-flex rounded-full border border-line bg-panel p-0.5">
                <button
                  type="button"
                  onClick={() => setExplodeFactor(0)}
                  className={`px-2.5 py-1 rounded-full text-xs transition ${
                    explodeFactor <= 0.01 ? 'bg-accent text-white font-semibold' : 'text-muted hover:text-ink'
                  }`}
                >
                  Stack
                </button>
                <button
                  type="button"
                  onClick={() => setExplodeFactor(0.55)}
                  className={`px-2.5 py-1 rounded-full text-xs transition ${
                    explodeFactor > 0.01 ? 'bg-accent text-white font-semibold' : 'text-muted hover:text-ink'
                  }`}
                >
                  Explode
                </button>
              </div>
            </div>
          </div>

          {layerSummary.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-line/60">
              <span className="text-xs text-muted mr-1">
                Monthly cut slabs:
              </span>
              {layerSummary.map((l) => {
                const itemKey = l.key || l.week;
                const visible = !hiddenWeeks[itemKey];
                return (
                  <button
                    key={itemKey}
                    type="button"
                    aria-pressed={visible}
                    title={`${l.code}${l.date ? ` (${l.date})` : ''} — ${l.volumeM3.toLocaleString()} m³ removed`}
                    onClick={() =>
                      setHiddenWeeks((prev) => ({
                        ...prev,
                        [itemKey]: !prev[itemKey],
                      }))
                    }
                    className={`px-2.5 py-1 rounded-full border text-xs transition ${
                      visible
                        ? 'border-line text-ink bg-panel font-semibold hover:border-accent/60'
                        : 'border-line/40 text-muted bg-canvas opacity-50 line-through'
                    }`}
                  >
                    {l.shortCode || l.code}
                  </button>
                );
              })}
              {Object.values(hiddenWeeks).some(Boolean) && (
                <button
                  type="button"
                  onClick={() => setHiddenWeeks({})}
                  className="px-2.5 py-1 rounded-full border border-line/60 text-xs text-accent hover:bg-accent/10 transition"
                >
                  Show all
                </button>
              )}
            </div>
          )}
        </div>
      )}
      {stackOnly && isEarthworks && focusMode === 'site' && clipEnabled && (
        <div
          aria-label="Section clipping plane controls"
          className="flex flex-wrap items-center gap-2.5 rounded-xl border border-line bg-canvas/80 px-3 py-2 text-xs"
        >
          <div className="inline-flex rounded-full border border-line bg-panel p-0.5">
            {[
              { id: 'x', label: 'E–W' },
              { id: 'z', label: 'N–S' },
              { id: 'y', label: 'Depth' },
            ].map((opt) => (
              <button
                key={opt.id}
                type="button"
                aria-pressed={clipAxis === opt.id}
                onClick={() => setClipAxis(opt.id)}
                className={`px-2.5 py-1 rounded-full text-xs transition ${
                  clipAxis === opt.id
                    ? 'bg-accent text-white font-semibold'
                    : 'text-muted hover:text-ink'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div className="flex flex-1 min-w-[160px] items-center gap-2">
            <input
              type="range"
              aria-label="Clipping plane position"
              min={0.02}
              max={0.98}
              step={0.005}
              value={clipFraction}
              onChange={(e) => setClipFraction(parseFloat(e.target.value))}
              className="flex-1 accent-accent cursor-pointer"
            />
            <span className="w-14 text-right text-ink tabular-nums">
              {clipStats
                ? clipStats.axis === 'y'
                  ? `${clipStats.coordM.toFixed(2)}m`
                  : `${clipStats.coordM >= 0 ? '+' : ''}${clipStats.coordM.toFixed(1)}m`
                : `${Math.round(clipFraction * 100)}%`}
            </span>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setClipFlipped((v) => !v)}
              aria-pressed={clipFlipped}
              title="Flip kept side of section plane"
              className={`flex items-center gap-1 px-2.5 py-1 rounded-full border text-xs transition ${
                clipFlipped
                  ? 'border-accent text-accent bg-accent/10 font-semibold'
                  : 'border-line text-ink bg-panel hover:border-accent/60'
              }`}
            >
              <ArrowLeftRight className="w-3 h-3" />
              Flip
            </button>
            <button
              type="button"
              onClick={() => {
                setClipFraction(0.5);
                setClipFlipped(false);
              }}
              title="Re-center section plane"
              className="flex items-center gap-1 px-2.5 py-1 rounded-full border border-line text-xs text-muted bg-panel hover:text-ink transition"
            >
              <RotateCcw className="w-3 h-3" />
              Reset
            </button>
          </div>
        </div>
      )}
      <p className="text-xs text-muted">
        {zone === 'huntington'
          ? 'Drag to rotate, scroll to zoom. Optical earthworks model (MoGe-2 depth, wall-toe anchored); volumes are estimates within the stated confidence band.'
          : zone === 'civil'
            ? 'Drag to rotate, scroll to zoom. Dual-camera stereo optical earthworks model (MoGe-2 + SAM 2.1 Hybrid AI rim, ±2.2% scale IQR); volumes are estimates within the stated confidence band.'
            : 'Drag to rotate, scroll to zoom. The model is fitted to the video; hidden sides and rubble volumes are estimates.'}
      </p>
    </section>
  );
}

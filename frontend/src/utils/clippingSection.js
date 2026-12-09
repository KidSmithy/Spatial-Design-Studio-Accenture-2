import * as THREE from 'three';

/**
 * Pure Three.js Interactive Clipping Section Controller for Earthworks Maquettes
 * ------------------------------------------------------------------------------
 * Renders a real-time, watertight solid cross-section cap via the WebGL stencil
 * buffer using the GLB's own embedded `Mat_Maquette_Cutaway_Earth` strata texture
 * aligned 1:1 to world elevation, paired with a subtle architectural section frame
 * and fast triangle-plane pit-floor elevation profile sampling.
 */

function nodeHasPrefix(obj, prefixes) {
  let cur = obj;
  while (cur) {
    const n = cur.name || '';
    if (n && prefixes.some((p) => n.startsWith(p))) return true;
    cur = cur.parent;
  }
  return false;
}

function getMaterials(mesh) {
  if (!mesh?.material) return [];
  return Array.isArray(mesh.material) ? mesh.material : [mesh.material];
}

/**
 * Extracts world-space triangle vertex coordinates from a BufferGeometry into a flat
 * Float32Array [x0,y0,z0, x1,y1,z1, x2,y2,z2, ...] for sub-millisecond plane intersection.
 */
function extractWorldTriangles(meshes) {
  const v0 = new THREE.Vector3();
  const v1 = new THREE.Vector3();
  const v2 = new THREE.Vector3();
  let totalTris = 0;

  for (const m of meshes) {
    const geom = m.geometry;
    const pos = geom?.attributes?.position;
    if (!pos) continue;
    const count = geom.index ? geom.index.count : pos.count;
    totalTris += Math.floor(count / 3);
  }

  const out = new Float32Array(totalTris * 9);
  let offset = 0;

  for (const m of meshes) {
    const geom = m.geometry;
    const pos = geom?.attributes?.position;
    if (!pos) continue;
    m.updateWorldMatrix(true, false);
    const mat = m.matrixWorld;
    const idx = geom.index;
    const count = idx ? idx.count : pos.count;

    for (let i = 0; i + 2 < count; i += 3) {
      const i0 = idx ? idx.getX(i) : i;
      const i1 = idx ? idx.getX(i + 1) : i + 1;
      const i2 = idx ? idx.getX(i + 2) : i + 2;
      v0.fromBufferAttribute(pos, i0).applyMatrix4(mat);
      v1.fromBufferAttribute(pos, i1).applyMatrix4(mat);
      v2.fromBufferAttribute(pos, i2).applyMatrix4(mat);
      out[offset++] = v0.x;
      out[offset++] = v0.y;
      out[offset++] = v0.z;
      out[offset++] = v1.x;
      out[offset++] = v1.y;
      out[offset++] = v1.z;
      out[offset++] = v2.x;
      out[offset++] = v2.y;
      out[offset++] = v2.z;
    }
  }

  return out;
}

/**
 * Computes live cross-section elevation metrics along a slice plane on the pit floor mesh.
 * - Vertical cuts ('x' or 'z'): exact triangle-plane intersections giving min/avg/max elevation & span.
 * - Horizontal cuts ('y'): percentage of pit floor vertices deeper than `coord`, plus deepest elevation.
 */
export function computeCrossSectionStats(pitFloorTriangles, axis, coord) {
  if (!pitFloorTriangles || pitFloorTriangles.length < 9) return null;

  if (axis === 'y') {
    let totalVerts = 0;
    let belowCount = 0;
    let minY = Infinity;
    let maxY = -Infinity;

    for (let i = 1; i < pitFloorTriangles.length; i += 3) {
      const y = pitFloorTriangles[i];
      totalVerts += 1;
      if (y < coord) belowCount += 1;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }

    if (totalVerts === 0) return null;
    return {
      axis: 'y',
      coordM: coord,
      belowPct: Math.round((100 * belowCount) / totalVerts),
      minElevM: minY,
      maxElevM: maxY,
    };
  }

  // Vertical cut: axis === 'x' (index 0, ortho index 2) or axis === 'z' (index 2, ortho index 0)
  const axisOff = axis === 'x' ? 0 : 2;
  const orthoOff = axis === 'x' ? 2 : 0;

  let minY = Infinity;
  let maxY = -Infinity;
  let sumY = 0;
  let minOrtho = Infinity;
  let maxOrtho = -Infinity;
  let count = 0;

  const eps = 1e-6;
  for (let i = 0; i < pitFloorTriangles.length; i += 9) {
    const a0 = pitFloorTriangles[i + axisOff] - coord;
    const a1 = pitFloorTriangles[i + 3 + axisOff] - coord;
    const a2 = pitFloorTriangles[i + 6 + axisOff] - coord;

    // Fast reject if all 3 vertices are strictly on the same side of the plane
    if ((a0 > eps && a1 > eps && a2 > eps) || (a0 < -eps && a1 < -eps && a2 < -eps)) {
      continue;
    }

    const edges = [
      [0, 3, a0, a1],
      [3, 6, a1, a2],
      [6, 0, a2, a0],
    ];

    for (let e = 0; e < 3; e += 1) {
      const [oA, oB, dA, dB] = edges[e];
      if ((dA >= 0 && dB <= 0) || (dA <= 0 && dB >= 0)) {
        const denom = dA - dB;
        const t = Math.abs(denom) > eps ? dA / denom : 0.5;
        const y = pitFloorTriangles[i + oA + 1] + t * (pitFloorTriangles[i + oB + 1] - pitFloorTriangles[i + oA + 1]);
        const o = pitFloorTriangles[i + oA + orthoOff] + t * (pitFloorTriangles[i + oB + orthoOff] - pitFloorTriangles[i + oA + orthoOff]);
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
        sumY += y;
        if (o < minOrtho) minOrtho = o;
        if (o > maxOrtho) maxOrtho = o;
        count += 1;
      }
    }
  }

  if (count === 0) {
    return {
      axis,
      coordM: coord,
      minElevM: null,
      maxElevM: null,
      avgElevM: null,
      spanM: 0,
      sampleCount: 0,
    };
  }

  return {
    axis,
    coordM: coord,
    minElevM: minY,
    maxElevM: maxY,
    avgElevM: sumY / count,
    spanM: Math.max(0, maxOrtho - minOrtho),
    minOrtho,
    maxOrtho,
    sampleCount: count,
  };
}

/**
 * Builds the Three.js clipping controller for a loaded Zone 1 / Zone 4 GLB scene.
 * Caller adds `controller.sectionGroup` to the Three.js scene and disposes via
 * `disposeClippingController(controller)` when switching models or unmounting.
 */
export function createClippingController(modelRoot) {
  if (!modelRoot) return null;
  modelRoot.updateMatrixWorld(true);

  const terrainMeshes = [];
  const deckMeshes = [];
  const pitFloorMeshes = [];
  const clippedMaterialsSet = new Set();
  const ownedMaterials = [];
  const ownedGeometries = [];
  let cutawayTexture = null;
  let deckColorHex = 0x8a8784;

  // Pass 1: Isolate DepthRuler_Pole & DepthTick_* by cloning their materials so they NEVER
  // inherit clippingPlanes from Datum_Curb_PitRim_* (which shares Mat_Datum_Gold in glTF).
  modelRoot.traverse((o) => {
    if (!o.isMesh) return;
    if (nodeHasPrefix(o, ['DepthRuler', 'DepthTick'])) {
      if (Array.isArray(o.material)) {
        const cloned = o.material.map((m) => m.clone());
        o.material = cloned;
        ownedMaterials.push(...cloned);
      } else if (o.material) {
        const cloned = o.material.clone();
        o.material = cloned;
        ownedMaterials.push(cloned);
      }
    }
  });

  // Pass 2: Classify terrain primitives, pit-floor surface, cutaway texture, and clipped context meshes.
  modelRoot.traverse((o) => {
    if (!o.isMesh) return;
    if (nodeHasPrefix(o, ['Weekly_Cut', 'Weekly_Fill', 'DepthRuler', 'DepthTick'])) return;

    const isTerrain = nodeHasPrefix(o, ['MoGe2_Terrain']);
    const isDeck = nodeHasPrefix(o, ['Substructure_NorthDeck']);
    const isContext = nodeHasPrefix(o, ['Datum_Curb', 'Wall_']);
    if (!isTerrain && !isDeck && !isContext) return;

    const mats = getMaterials(o);
    for (const m of mats) {
      clippedMaterialsSet.add(m);
      if (isTerrain && m.name === 'Mat_Maquette_Cutaway_Earth' && m.map && !cutawayTexture) {
        cutawayTexture = m.map;
      }
      if (
        isTerrain &&
        (m.name === 'Mat_Maquette_PitFloor_Photo' || m.name === 'Mat_Maquette_PitFloor_FrozenM08')
      ) {
        pitFloorMeshes.push(o);
      }
      if (isDeck && m.name === 'Mat_Maquette_NorthDeck_Wall' && m.color) {
        deckColorHex = m.color.getHex();
      }
    }

    if (isTerrain) {
      terrainMeshes.push(o);
    } else if (isDeck) {
      deckMeshes.push(o);
    }
  });

  if (!terrainMeshes.length) return null;

  // Compute exact world-space bounding box of the terrain solid (+ tall North Deck if present)
  const terrainBounds = new THREE.Box3();
  for (const mesh of terrainMeshes) {
    terrainBounds.expandByObject(mesh);
  }
  for (const mesh of deckMeshes) {
    terrainBounds.expandByObject(mesh);
  }

  const plane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
  const sectionGroup = new THREE.Group();
  sectionGroup.name = 'ThreeJS_ClippingSection';
  sectionGroup.visible = false;

  // 1. Stencil Back-Face & Front-Face Passes over ALL 3 terrain primitives (closed solid!)
  const stencilBackMat = new THREE.MeshBasicMaterial({
    depthWrite: false,
    depthTest: false,
    colorWrite: false,
    side: THREE.BackSide,
    stencilWrite: true,
    stencilFunc: THREE.AlwaysStencilFunc,
    stencilFail: THREE.IncrementWrapStencilOp,
    stencilZFail: THREE.IncrementWrapStencilOp,
    stencilZPass: THREE.IncrementWrapStencilOp,
    clippingPlanes: [plane],
  });

  const stencilFrontMat = new THREE.MeshBasicMaterial({
    depthWrite: false,
    depthTest: false,
    colorWrite: false,
    side: THREE.FrontSide,
    stencilWrite: true,
    stencilFunc: THREE.AlwaysStencilFunc,
    stencilFail: THREE.DecrementWrapStencilOp,
    stencilZFail: THREE.DecrementWrapStencilOp,
    stencilZPass: THREE.DecrementWrapStencilOp,
    clippingPlanes: [plane],
  });
  ownedMaterials.push(stencilBackMat, stencilFrontMat);

  for (const mesh of terrainMeshes) {
    const backMesh = new THREE.Mesh(mesh.geometry, stencilBackMat);
    backMesh.matrixAutoUpdate = false;
    backMesh.matrix.copy(mesh.matrixWorld);
    backMesh.renderOrder = 1;
    backMesh.frustumCulled = false;
    sectionGroup.add(backMesh);

    const frontMesh = new THREE.Mesh(mesh.geometry, stencilFrontMat);
    frontMesh.matrixAutoUpdate = false;
    frontMesh.matrix.copy(mesh.matrixWorld);
    frontMesh.renderOrder = 1;
    frontMesh.frustumCulled = false;
    sectionGroup.add(frontMesh);
  }

  // 2. Stratified Earth Solid Cap Quad (4 vertices, 2 triangles, updated in-place per slice)
  const capGeom = new THREE.BufferGeometry();
  const capPositions = new Float32Array(4 * 3);
  const capNormals = new Float32Array(4 * 3);
  const capUvs = new Float32Array(4 * 2);
  capGeom.setAttribute('position', new THREE.BufferAttribute(capPositions, 3));
  capGeom.setAttribute('normal', new THREE.BufferAttribute(capNormals, 3));
  capGeom.setAttribute('uv', new THREE.BufferAttribute(capUvs, 2));
  capGeom.setIndex([0, 1, 2, 0, 2, 3]);
  ownedGeometries.push(capGeom);

  const capMat = new THREE.MeshStandardMaterial({
    color: cutawayTexture ? 0xffffff : 0xb8864b,
    map: cutawayTexture || null,
    roughness: 0.84,
    metalness: 0.0,
    side: THREE.DoubleSide,
    stencilWrite: true,
    stencilRef: 0,
    stencilFunc: THREE.NotEqualStencilFunc,
    stencilFail: THREE.ReplaceStencilOp,
    stencilZFail: THREE.ReplaceStencilOp,
    stencilZPass: THREE.ReplaceStencilOp,
  });
  ownedMaterials.push(capMat);

  const capMesh = new THREE.Mesh(capGeom, capMat);
  capMesh.name = 'ThreeJS_ClippingCap';
  capMesh.renderOrder = 2;
  capMesh.frustumCulled = false;
  capMesh.receiveShadow = true;
  sectionGroup.add(capMesh);

  // 2b. Optional Tall North Concrete Deck Solid Cap (renderOrder 3..4)
  let deckCapGeom = null;
  let deckCapGroup = null;
  if (deckMeshes.length) {
    deckCapGroup = new THREE.Group();
    deckCapGroup.name = 'ThreeJS_NorthDeckCap';
    for (const mesh of deckMeshes) {
      const bm = new THREE.Mesh(mesh.geometry, stencilBackMat);
      bm.matrixAutoUpdate = false;
      bm.matrix.copy(mesh.matrixWorld);
      bm.renderOrder = 3;
      bm.frustumCulled = false;
      deckCapGroup.add(bm);

      const fm = new THREE.Mesh(mesh.geometry, stencilFrontMat);
      fm.matrixAutoUpdate = false;
      fm.matrix.copy(mesh.matrixWorld);
      fm.renderOrder = 3;
      fm.frustumCulled = false;
      deckCapGroup.add(fm);
    }
    deckCapGeom = new THREE.BufferGeometry();
    deckCapGeom.setAttribute('position', new THREE.BufferAttribute(new Float32Array(4 * 3), 3));
    deckCapGeom.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(4 * 3), 3));
    deckCapGeom.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(4 * 2), 2));
    deckCapGeom.setIndex([0, 1, 2, 0, 2, 3]);
    ownedGeometries.push(deckCapGeom);

    const deckCapMat = new THREE.MeshStandardMaterial({
      color: deckColorHex,
      roughness: 0.88,
      metalness: 0.0,
      side: THREE.DoubleSide,
      stencilWrite: true,
      stencilRef: 0,
      stencilFunc: THREE.NotEqualStencilFunc,
      stencilFail: THREE.ReplaceStencilOp,
      stencilZFail: THREE.ReplaceStencilOp,
      stencilZPass: THREE.ReplaceStencilOp,
    });
    ownedMaterials.push(deckCapMat);

    const dCapMesh = new THREE.Mesh(deckCapGeom, deckCapMat);
    dCapMesh.renderOrder = 4;
    dCapMesh.frustumCulled = false;
    dCapMesh.receiveShadow = true;
    deckCapGroup.add(dCapMesh);
    sectionGroup.add(deckCapGroup);
  }

  // 3. Subtle Architectural Wireframe Section Frame (4 outer edges)
  const frameGeom = new THREE.BufferGeometry();
  const framePositions = new Float32Array(8 * 3); // 4 line segments = 8 vertices
  frameGeom.setAttribute('position', new THREE.BufferAttribute(framePositions, 3));
  ownedGeometries.push(frameGeom);

  const frameMat = new THREE.LineBasicMaterial({
    color: 0xe5be46,
    transparent: true,
    opacity: 0.72,
    depthWrite: false,
  });
  ownedMaterials.push(frameMat);

  const frameLines = new THREE.LineSegments(frameGeom, frameMat);
  frameLines.name = 'ThreeJS_ClippingFrame';
  frameLines.renderOrder = 3;
  frameLines.frustumCulled = false;
  sectionGroup.add(frameLines);

  // 4. Container for optional stacked/exploded weekly layer stencil caps & hairline week seams
  const layerCapsGroup = new THREE.Group();
  layerCapsGroup.name = 'ThreeJS_WeeklyLayerCaps';
  sectionGroup.add(layerCapsGroup);

  const seamGeom = new THREE.BufferGeometry();
  seamGeom.setAttribute('position', new THREE.BufferAttribute(new Float32Array(0), 3));
  ownedGeometries.push(seamGeom);

  const seamMat = new THREE.LineBasicMaterial({
    color: 0xe5be46,
    transparent: true,
    opacity: 0.85,
    depthWrite: false,
  });
  ownedMaterials.push(seamMat);

  const seamLines = new THREE.LineSegments(seamGeom, seamMat);
  seamLines.name = 'ThreeJS_WeeklySeamLines';
  seamLines.renderOrder = 32;
  seamLines.frustumCulled = false;
  seamLines.visible = false;
  sectionGroup.add(seamLines);

  // Pre-extract pit-floor triangles for instant cross-section depth readout
  const pitFloorTriangles = extractWorldTriangles(
    pitFloorMeshes.length ? pitFloorMeshes : terrainMeshes
  );

  return {
    plane,
    sectionGroup,
    terrainBounds,
    cutawayTexture,
    stencilBackMat,
    stencilFrontMat,
    capMat,
    clippedMaterials: Array.from(clippedMaterialsSet),
    capGeom,
    deckCapGeom,
    deckCapGroup,
    deckMeshes,
    frameGeom,
    layerCapsGroup,
    layerCapEntries: [],
    seamGeom,
    seamLines,
    pitFloorTriangles,
    ownedMaterials,
    ownedGeometries,
  };
}

/**
 * Detaches any previously attached weekly excavation layers from the clipping controller
 * and disposes their per-layer cap geometries.
 */
export function detachWeeklyLayers(controller) {
  if (!controller) return;
  for (const entry of controller.layerCapEntries || []) {
    for (const m of entry.layer.materials || []) {
      m.clippingPlanes = [];
      m.clipShadows = false;
    }
    entry.capGeom.dispose();
  }
  controller.layerCapEntries = [];
  if (controller.layerCapsGroup) {
    controller.layerCapsGroup.clear();
  }
  if (controller.seamLines) {
    controller.seamLines.visible = false;
  }
}

/**
 * Registers a built `weeklyLayers` stack with the clipping controller so every visible
 * weekly slab gets its own sequential watertight stencil cap (depth-locked UVs even when
 * exploded!) and hairline week-boundary seam lines on vertical cuts.
 */
export function attachWeeklyLayers(controller, layerStack) {
  if (!controller) return;
  detachWeeklyLayers(controller);
  if (!layerStack?.layers?.length) return;

  const { stencilBackMat, stencilFrontMat, capMat, layerCapsGroup } = controller;
  const entries = [];

  for (let i = 0; i < layerStack.layers.length; i += 1) {
    const layer = layerStack.layers[i];
    const entryGroup = new THREE.Group();
    entryGroup.name = `StencilCap_${layer.code}`;
    entryGroup.visible = false;

    const stencilOrder = 5 + i * 2;
    const capOrder = 6 + i * 2;

    const backMesh = new THREE.Mesh(layer.mesh.geometry, stencilBackMat);
    backMesh.renderOrder = stencilOrder;
    backMesh.frustumCulled = false;

    const frontMesh = new THREE.Mesh(layer.mesh.geometry, stencilFrontMat);
    frontMesh.renderOrder = stencilOrder;
    frontMesh.frustumCulled = false;

    const stencilHolder = new THREE.Group();
    stencilHolder.add(backMesh, frontMesh);
    entryGroup.add(stencilHolder);

    const lCapGeom = new THREE.BufferGeometry();
    lCapGeom.setAttribute('position', new THREE.BufferAttribute(new Float32Array(4 * 3), 3));
    lCapGeom.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(4 * 3), 3));
    lCapGeom.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(4 * 2), 2));
    lCapGeom.setIndex([0, 1, 2, 0, 2, 3]);

    const lCapMesh = new THREE.Mesh(lCapGeom, capMat);
    lCapMesh.renderOrder = capOrder;
    lCapMesh.frustumCulled = false;
    lCapMesh.receiveShadow = true;
    entryGroup.add(lCapMesh);

    layerCapsGroup.add(entryGroup);
    entries.push({
      layer,
      entryGroup,
      stencilHolder,
      capGeom: lCapGeom,
    });
  }

  controller.layerCapEntries = entries;
}

/**
 * Intersects a layer's bottom surface triangles with a vertical clipping plane (`x` or `z`)
 * to emit crisp hairline week-boundary seam segments on the sliced cross-section face.
 */
function appendPlaneSeamSegments(outCoords, triangles, axis, coord, liftY, nudgeSign) {
  if (!triangles || triangles.length < 9) return;
  const axisOff = axis === 'x' ? 0 : 2;
  const orthoOff = axis === 'x' ? 2 : 0;
  const eps = 1e-6;
  const planeCoord = coord + nudgeSign * 0.028;

  for (let i = 0; i < triangles.length; i += 9) {
    const a0 = triangles[i + axisOff] - coord;
    const a1 = triangles[i + 3 + axisOff] - coord;
    const a2 = triangles[i + 6 + axisOff] - coord;
    if ((a0 > eps && a1 > eps && a2 > eps) || (a0 < -eps && a1 < -eps && a2 < -eps)) {
      continue;
    }

    const hits = [];
    const edges = [
      [0, 3, a0, a1],
      [3, 6, a1, a2],
      [6, 0, a2, a0],
    ];
    for (let e = 0; e < 3; e += 1) {
      const [oA, oB, dA, dB] = edges[e];
      if ((dA >= 0 && dB <= 0) || (dA <= 0 && dB >= 0)) {
        const denom = dA - dB;
        const t = Math.abs(denom) > eps ? dA / denom : 0.5;
        const y = triangles[i + oA + 1] + t * (triangles[i + oB + 1] - triangles[i + oA + 1]) + liftY;
        const o = triangles[i + oA + orthoOff] + t * (triangles[i + oB + orthoOff] - triangles[i + oA + orthoOff]);
        hits.push([y, o]);
      }
    }

    if (hits.length >= 2) {
      const pA = hits[0];
      const pB = hits[1];
      if (Math.abs(pA[0] - pB[0]) + Math.abs(pA[1] - pB[1]) > 1e-4) {
        if (axis === 'x') {
          outCoords.push(planeCoord, pA[0], pA[1], planeCoord, pB[0], pB[1]);
        } else {
          outCoords.push(pA[1], pA[0], planeCoord, pB[1], pB[0], planeCoord);
        }
      }
    }
  }
}

function setQuadAttributes(geom, p0, p1, p2, p3, normal, uv0, uv1, uv2, uv3) {
  const pos = geom.attributes.position.array;
  const nrm = geom.attributes.normal.array;
  const uv = geom.attributes.uv.array;
  const pts = [p0, p1, p2, p3];
  const uvs = [uv0, uv1, uv2, uv3];

  for (let i = 0; i < 4; i += 1) {
    pos[i * 3] = pts[i][0];
    pos[i * 3 + 1] = pts[i][1];
    pos[i * 3 + 2] = pts[i][2];
    nrm[i * 3] = normal[0];
    nrm[i * 3 + 1] = normal[1];
    nrm[i * 3 + 2] = normal[2];
    uv[i * 2] = uvs[i][0];
    uv[i * 2 + 1] = uvs[i][1];
  }

  geom.attributes.position.needsUpdate = true;
  geom.attributes.normal.needsUpdate = true;
  geom.attributes.uv.needsUpdate = true;
  geom.computeBoundingSphere();
}

function setFrameSegments(geom, p0, p1, p2, p3) {
  const pos = geom.attributes.position.array;
  const segs = [
    [p0, p1],
    [p1, p2],
    [p2, p3],
    [p3, p0],
  ];
  let idx = 0;
  for (let s = 0; s < 4; s += 1) {
    const [a, b] = segs[s];
    pos[idx++] = a[0];
    pos[idx++] = a[1];
    pos[idx++] = a[2];
    pos[idx++] = b[0];
    pos[idx++] = b[1];
    pos[idx++] = b[2];
  }
  geom.attributes.position.needsUpdate = true;
  geom.computeBoundingSphere();
}

/**
 * Updates the active clipping plane, stencil cap quad + strata UVs, wireframe frame,
 * and returns live cross-section elevation stats (or null when disabled).
 */
export function updateClippingPlane(controller, { enabled, axis = 'x', fraction = 0.5, flipped = false } = {}) {
  if (!controller) return null;

  const {
    plane,
    sectionGroup,
    terrainBounds,
    clippedMaterials,
    capGeom,
    deckCapGeom,
    deckCapGroup,
    deckMeshes = [],
    frameGeom,
    layerCapEntries = [],
    seamGeom,
    seamLines,
    pitFloorTriangles,
  } = controller;

  if (!enabled) {
    for (const m of clippedMaterials) {
      if (m.clippingPlanes && m.clippingPlanes.length) {
        m.clippingPlanes = [];
        m.clipShadows = false;
      }
    }
    for (const entry of layerCapEntries) {
      entry.entryGroup.visible = false;
      for (const m of entry.layer.materials || []) {
        if (m.clippingPlanes && m.clippingPlanes.length) {
          m.clippingPlanes = [];
          m.clipShadows = false;
        }
      }
    }
    if (seamLines) seamLines.visible = false;
    sectionGroup.visible = false;
    return null;
  }

  const f = THREE.MathUtils.clamp(Number(fraction) || 0.5, 0.02, 0.98);
  const { min, max } = terrainBounds;
  const baseY = min.y;
  const topY = Math.max(max.y, 0.0);
  const depthSpan = Math.max(Math.abs(baseY), 0.1);
  // glTF textures load with flipY=false: v=0.0 is top (grade 0m), v=1.0 is bottom (baseY).
  const yToUvV = (y) => 1.0 - THREE.MathUtils.clamp((y - baseY) / depthSpan, 0.0, 1.0);

  let maxLayerTopY = topY;
  let activeLayerCount = 0;
  for (const entry of layerCapEntries) {
    if (entry.layer.visible) {
      activeLayerCount += 1;
      const layerTop = entry.layer.bounds.max.y + (entry.layer.liftY || 0);
      if (layerTop > maxLayerTopY) maxLayerTopY = layerTop;
    }
  }

  const pad = 0.55;
  const xLo = min.x - pad;
  const xHi = max.x + pad;
  const zLo = min.z - pad;
  const zHi = max.z + pad;
  const yLo = baseY;
  const yHi = topY + 0.15;
  const frameYHi = maxLayerTopY + 0.20;

  let coord = 0;
  const normal = new THREE.Vector3();

  if (axis === 'x') {
    coord = THREE.MathUtils.lerp(min.x, max.x, f);
  } else if (axis === 'z') {
    coord = THREE.MathUtils.lerp(min.z, max.z, f);
  } else {
    const yMinSlice = min.y + 0.12;
    const yMaxSlice = Math.max(yMinSlice + 0.1, maxLayerTopY - 0.05);
    coord = THREE.MathUtils.lerp(yMinSlice, yMaxSlice, f);
  }

  const stats = computeCrossSectionStats(pitFloorTriangles, axis, coord);

  if (axis === 'x') {
    // Default (flipped=false): keep x <= coord (normal -X), cut face looks toward +X
    normal.set(flipped ? 1 : -1, 0, 0);
    plane.set(normal, flipped ? -coord : coord);

    const outN = [-normal.x, 0, 0];
    const vBot = yToUvV(yLo);
    const vTop = yToUvV(yHi);
    setQuadAttributes(
      capGeom,
      [coord, yLo, zLo],
      [coord, yLo, zHi],
      [coord, yHi, zHi],
      [coord, yHi, zLo],
      outN,
      [0, vBot],
      [1, vBot],
      [1, vTop],
      [0, vTop]
    );
    if (deckCapGeom) {
      setQuadAttributes(deckCapGeom, [coord, yLo, zLo], [coord, yLo, zHi], [coord, yHi, zHi], [coord, yHi, zLo], outN, [0, 0], [1, 0], [1, 1], [0, 1]);
    }
    const fzLo = stats?.sampleCount > 0 ? stats.minOrtho - pad : zLo;
    const fzHi = stats?.sampleCount > 0 ? stats.maxOrtho + pad : zHi;
    setFrameSegments(
      frameGeom,
      [coord, yLo, fzLo],
      [coord, yLo, fzHi],
      [coord, frameYHi, fzHi],
      [coord, frameYHi, fzLo]
    );
  } else if (axis === 'z') {
    // Default (flipped=false): keep z <= coord (normal -Z), cut face looks toward +Z
    normal.set(0, 0, flipped ? 1 : -1);
    plane.set(normal, flipped ? -coord : coord);

    const outN = [0, 0, -normal.z];
    const vBot = yToUvV(yLo);
    const vTop = yToUvV(yHi);
    setQuadAttributes(
      capGeom,
      [xLo, yLo, coord],
      [xHi, yLo, coord],
      [xHi, yHi, coord],
      [xLo, yHi, coord],
      outN,
      [0, vBot],
      [1, vBot],
      [1, vTop],
      [0, vTop]
    );
    if (deckCapGeom) {
      setQuadAttributes(deckCapGeom, [xLo, yLo, coord], [xHi, yLo, coord], [xHi, yHi, coord], [xLo, yHi, coord], outN, [0, 0], [1, 0], [1, 1], [0, 1]);
    }
    const fxLo = stats?.sampleCount > 0 ? stats.minOrtho - pad : xLo;
    const fxHi = stats?.sampleCount > 0 ? stats.maxOrtho + pad : xHi;
    setFrameSegments(
      frameGeom,
      [fxLo, yLo, coord],
      [fxHi, yLo, coord],
      [fxHi, frameYHi, coord],
      [fxLo, frameYHi, coord]
    );
  } else {
    // Horizontal Depth slice ('y')
    // Default (flipped=false): keep y <= coord (normal -Y), cut face looks UP (+Y)
    normal.set(0, flipped ? 1 : -1, 0);
    plane.set(normal, flipped ? -coord : coord);

    const outN = [0, -normal.y, 0];
    // Sample a narrow horizontal strata band around the exact slice elevation `coord`
    const vMid = yToUvV(coord);
    const vA = Math.max(0.01, vMid - 0.012);
    const vB = Math.min(0.99, vMid + 0.012);
    setQuadAttributes(
      capGeom,
      [xLo, coord, zLo],
      [xHi, coord, zLo],
      [xHi, coord, zHi],
      [xLo, coord, zHi],
      outN,
      [0, vA],
      [1, vA],
      [1, vB],
      [0, vB]
    );
    if (deckCapGeom) {
      setQuadAttributes(deckCapGeom, [xLo, coord, zLo], [xHi, coord, zLo], [xHi, coord, zHi], [xLo, coord, zHi], outN, [0, 0], [1, 0], [1, 1], [0, 1]);
    }
    setFrameSegments(
      frameGeom,
      [xLo, coord, zLo],
      [xHi, coord, zLo],
      [xHi, coord, zHi],
      [xLo, coord, zHi]
    );
  }

  for (const m of clippedMaterials) {
    if (!m.clippingPlanes || m.clippingPlanes.length !== 1 || m.clippingPlanes[0] !== plane) {
      m.clippingPlanes = [plane];
      m.clipShadows = true;
    }
  }

  // Update per-layer stencil caps (depth-locked strata UVs even when lifted!) & hairline week seams
  const seamCoords = [];
  for (const entry of layerCapEntries) {
    const { layer, entryGroup, stencilHolder, capGeom: lCapGeom } = entry;
    const isVis = Boolean(layer.visible);
    entryGroup.visible = isVis;

    for (const m of layer.materials || []) {
      if (isVis) {
        if (!m.clippingPlanes || m.clippingPlanes.length !== 1 || m.clippingPlanes[0] !== plane) {
          m.clippingPlanes = [plane];
          m.clipShadows = true;
        }
      } else if (m.clippingPlanes && m.clippingPlanes.length) {
        m.clippingPlanes = [];
        m.clipShadows = false;
      }
    }

    if (!isVis) continue;

    const liftY = layer.liftY || 0;
    stencilHolder.position.y = liftY;

    const lyMin = layer.bounds.min.y + liftY - 0.02;
    const lyMax = layer.bounds.max.y + liftY + 0.02;

    if (axis === 'x') {
      const outN = [-normal.x, 0, 0];
      const vBot = yToUvV(lyMin - liftY);
      const vTop = yToUvV(lyMax - liftY);
      setQuadAttributes(
        lCapGeom,
        [coord, lyMin, zLo],
        [coord, lyMin, zHi],
        [coord, lyMax, zHi],
        [coord, lyMax, zLo],
        outN,
        [0, vBot],
        [1, vBot],
        [1, vTop],
        [0, vTop]
      );
      appendPlaneSeamSegments(seamCoords, layer.seamTriangles, 'x', coord, liftY, outN[0]);
    } else if (axis === 'z') {
      const outN = [0, 0, -normal.z];
      const vBot = yToUvV(lyMin - liftY);
      const vTop = yToUvV(lyMax - liftY);
      setQuadAttributes(
        lCapGeom,
        [xLo, lyMin, coord],
        [xHi, lyMin, coord],
        [xHi, lyMax, coord],
        [xLo, lyMax, coord],
        outN,
        [0, vBot],
        [1, vBot],
        [1, vTop],
        [0, vTop]
      );
      appendPlaneSeamSegments(seamCoords, layer.seamTriangles, 'z', coord, liftY, outN[2]);
    } else {
      const outN = [0, -normal.y, 0];
      const vMid = yToUvV(coord - liftY);
      const vA = Math.max(0.01, vMid - 0.012);
      const vB = Math.min(0.99, vMid + 0.012);
      setQuadAttributes(
        lCapGeom,
        [xLo, coord, zLo],
        [xHi, coord, zLo],
        [xHi, coord, zHi],
        [xLo, coord, zHi],
        outN,
        [0, vA],
        [1, vA],
        [1, vB],
        [0, vB]
      );
    }
  }

  if (seamGeom && seamLines) {
    if (seamCoords.length >= 6) {
      seamGeom.setAttribute('position', new THREE.BufferAttribute(new Float32Array(seamCoords), 3));
      seamGeom.computeBoundingSphere();
      seamLines.visible = true;
    } else {
      seamLines.visible = false;
    }
  }

  if (deckCapGroup) {
    // Respect North Deck visibility toggle in ModelViewer
    const deckVis = deckMeshes.some((m) => {
      let cur = m;
      while (cur) {
        if (!cur.visible) return false;
        cur = cur.parent;
      }
      return true;
    });
    deckCapGroup.visible = deckVis;
  }

  sectionGroup.visible = true;
  return stats ? { ...stats, activeLayerCount } : null;
}

/**
 * Cleanly disposes all stencil pass materials, cap/frame geometries, and cloned ruler materials.
 * Does NOT dispose shared GLB textures or terrain geometries.
 */
export function disposeClippingController(controller) {
  if (!controller) return;
  detachWeeklyLayers(controller);
  for (const m of controller.clippedMaterials || []) {
    m.clippingPlanes = [];
    m.clipShadows = false;
  }
  for (const g of controller.ownedGeometries || []) {
    g.dispose();
  }
  for (const m of controller.ownedMaterials || []) {
    m.dispose();
  }
}

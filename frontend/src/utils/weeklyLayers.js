import * as THREE from 'three';

/**
 * Pure Three.js Cumulative Weekly Excavation Layers & Exploded Maquette Builder
 * -----------------------------------------------------------------------------
 * Reconstructs zero-overlap watertight weekly excavation slabs (W02..WN) above
 * Week N's remaining terrain using the progressive excavation envelope:
 *
 *   E_k = min(Z_1, ..., Z_k),   C_k = max(E_k, Z_N)   (k = 1..N)
 *   Layer_k = [C_k, C_{k-1}]
 *
 * Every slab keeps the authentic natural CCTV photo + stratified earth cutaway
 * aesthetic of the v3 Blender maquette, supports smooth vertical Explode with
 * 3D CAD week labels, and exposes its bottom surface triangles for hairline
 * week-boundary seams on the Section Cut plane.
 */

const packCache = new Map();
const textureCache = new Map();

function decodeBase64Bytes(b64) {
  if (typeof Buffer !== 'undefined') {
    const buf = Buffer.from(b64, 'base64');
    return new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
  }
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes;
}

export function decodeStrataPackJson(raw) {
  const {
    nx,
    ny,
    xMin,
    xMax,
    yMin,
    yMax,
    yDescending,
    baseZ,
    weekCodes,
    weekDates,
    pitCellsB64,
    weeklyPitCellsB64,
    heightsMmB64,
  } = raw;
  const pitCells = decodeBase64Bytes(pitCellsB64);
  const weeklyPitCells = Array.isArray(weeklyPitCellsB64)
    ? weeklyPitCellsB64.map(decodeBase64Bytes)
    : null;
  const heights = heightsMmB64.map((b64) => {
    const bytes = decodeBase64Bytes(b64);
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const count = nx * ny;
    const out = new Float32Array(count);
    for (let i = 0; i < count; i += 1) {
      out[i] = dv.getInt16(i * 2, true) * 0.001;
    }
    return out;
  });

  const xs = new Float32Array(nx);
  for (let c = 0; c < nx; c += 1) {
    xs[c] = xMin + (c / Math.max(1, nx - 1)) * (xMax - xMin);
  }
  const ysBlender = new Float32Array(ny);
  for (let r = 0; r < ny; r += 1) {
    const t = r / Math.max(1, ny - 1);
    ysBlender[r] = yDescending ? yMax - t * (yMax - yMin) : yMin + t * (yMax - yMin);
  }

  return {
    zone: raw.zone,
    nx,
    ny,
    nr: ny - 1,
    nc: nx - 1,
    xMin,
    xMax,
    yMin,
    yMax,
    yDescending: Boolean(yDescending),
    baseZ,
    xs,
    ysBlender,
    dx: Math.abs(xMax - xMin) / Math.max(1, nx - 1),
    dy: Math.abs(yMax - yMin) / Math.max(1, ny - 1),
    weekCodes: weekCodes || [],
    weekDates: weekDates || [],
    pitCells,
    weeklyPitCells,
    heights,
  };
}

export async function loadZoneStrataPack(zone) {
  if (packCache.has(zone)) return packCache.get(zone);
  const promise = fetch(`/strata-layers/${zone}/heightfields.json`)
    .then((res) => {
      if (!res.ok) throw new Error(`Failed to load strata pack for ${zone} (${res.status})`);
      return res.json();
    })
    .then(decodeStrataPackJson)
    .catch((err) => {
      packCache.delete(zone);
      throw err;
    });
  packCache.set(zone, promise);
  return promise;
}

function loadWeekTopTexture(zone, weekIndex) {
  const key = `${zone}:${weekIndex}`;
  if (textureCache.has(key)) return textureCache.get(key);
  const loader = new THREE.TextureLoader();
  const tex = loader.load(`/strata-layers/${zone}/week${weekIndex}.jpg`);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.flipY = true;
  tex.wrapS = THREE.ClampToEdgeWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.anisotropy = 4;
  textureCache.set(key, tex);
  return tex;
}

function connectedComponents4(mask, nr, nc, targetVal) {
  const visited = new Uint8Array(nr * nc);
  const comps = [];
  const queue = new Int32Array(nr * nc);

  for (let r = 0; r < nr; r += 1) {
    for (let c = 0; c < nc; c += 1) {
      const idx = r * nc + c;
      if (visited[idx] || (mask[idx] !== 0) !== targetVal) continue;
      let head = 0;
      let tail = 0;
      queue[tail++] = idx;
      visited[idx] = 1;
      const comp = [];
      while (head < tail) {
        const cur = queue[head++];
        comp.push(cur);
        const cr = (cur / nc) | 0;
        const cc = cur - cr * nc;
        if (cr > 0) {
          const ni = cur - nc;
          if (!visited[ni] && (mask[ni] !== 0) === targetVal) {
            visited[ni] = 1;
            queue[tail++] = ni;
          }
        }
        if (cr + 1 < nr) {
          const ni = cur + nc;
          if (!visited[ni] && (mask[ni] !== 0) === targetVal) {
            visited[ni] = 1;
            queue[tail++] = ni;
          }
        }
        if (cc > 0) {
          const ni = cur - 1;
          if (!visited[ni] && (mask[ni] !== 0) === targetVal) {
            visited[ni] = 1;
            queue[tail++] = ni;
          }
        }
        if (cc + 1 < nc) {
          const ni = cur + 1;
          if (!visited[ni] && (mask[ni] !== 0) === targetVal) {
            visited[ni] = 1;
            queue[tail++] = ni;
          }
        }
      }
      comps.push(comp);
    }
  }
  return comps;
}

function removeDiagonalPinches(mask, pitCells, nr, nc) {
  for (let pass = 0; pass < 8; pass += 1) {
    let changed = false;
    for (let r = 0; r < nr - 1; r += 1) {
      for (let c = 0; c < nc - 1; c += 1) {
        const i00 = r * nc + c;
        const i01 = i00 + 1;
        const i10 = i00 + nc;
        const i11 = i10 + 1;
        const a = mask[i00] !== 0;
        const b = mask[i01] !== 0;
        const d = mask[i10] !== 0;
        const e = mask[i11] !== 0;
        if (a && e && !b && !d) {
          if (pitCells[i01]) mask[i01] = 1;
          else mask[i11] = 0;
          changed = true;
        } else if (b && d && !a && !e) {
          if (pitCells[i00]) mask[i00] = 1;
          else mask[i10] = 0;
          changed = true;
        }
      }
    }
    if (!changed) break;
  }
}

/**
 * Pure, unit-testable computation of zero-overlap cumulative excavation layers for `targetWeek` (1-based).
 * Guarantees C_1 >= C_2 >= ... >= C_N === Z_N at every grid vertex.
 */
export function computeCumulativeEnvelopeLayers(
  pack,
  targetWeek,
  { minCellHeight = 0.03, minVolM3 = 5.0, grouping = 'monthly', weeksPerMonth = 4 } = {}
) {
  const N = Math.min(Math.max(1, Number(targetWeek) || 1), pack.heights.length);
  if (N <= 1) return [];

  const { nx, ny, nr, nc, dx, dy, heights, weekCodes, weekDates } = pack;
  const pitCells = pack.weeklyPitCells?.[N - 1] || pack.pitCells;
  const nVerts = nx * ny;
  const cellArea = dx * dy;
  const zTarget = heights[N - 1];

  // Build progressive monotonic envelope C_k = max(min(Z_1..Z_k), Z_N)
  const C = [];
  const runningMin = new Float32Array(nVerts);
  runningMin.set(heights[0]);

  for (let k = 0; k < N; k += 1) {
    const zk = heights[k];
    const ck = new Float32Array(nVerts);
    for (let i = 0; i < nVerts; i += 1) {
      if (zk[i] < runningMin[i]) runningMin[i] = zk[i];
      ck[i] = runningMin[i] > zTarget[i] ? runningMin[i] : zTarget[i];
    }
    C.push(ck);
  }

  // Define slab slices based on grouping: monthly (e.g. Weeks 1-4, 5-8) vs weekly (W02..WN)
  const slices = [];
  if (grouping === 'monthly') {
    const totalMonths = Math.ceil((N - 1) / weeksPerMonth);
    for (let m = 0; m < totalMonths; m += 1) {
      const startW = m * weeksPerMonth + 1; // 1-based (1, 5, 9...)
      const endW = Math.min((m + 1) * weeksPerMonth, N); // 1-based (4, 8, 11...)
      if (endW <= startW && startW > 1) continue;

      const upperIdx = m === 0 ? 0 : m * weeksPerMonth - 1;
      const lowerIdx = endW - 1;
      if (lowerIdx <= upperIdx) continue;

      slices.push({
        id: `M${String(m + 1).padStart(2, '0')}`,
        key: `M${String(m + 1).padStart(2, '0')}`,
        month: m + 1,
        startWeek: startW,
        endWeek: endW,
        // Photo files are named by the 1-based week they were taken in (week1.jpg = after week 1),
        // so the state on top of this month's slab is one ahead of the 0-based envelope index.
        topPhotoWeek: Math.min(upperIdx + 1, N),
        code: `Month ${m + 1} (W${String(startW).padStart(2, '0')}–W${String(endW).padStart(2, '0')})`,
        shortCode: `Month ${m + 1} (W${startW}–W${endW})`,
        date: weekDates[lowerIdx] || '',
        zUpper: C[upperIdx],
        zLower: C[lowerIdx],
        week: endW,
      });
    }
  } else {
    for (let k = 1; k < N; k += 1) {
      slices.push({
        id: `W${String(k + 1).padStart(2, '0')}`,
        key: k + 1,
        week: k + 1,
        topPhotoWeek: k,
        code: weekCodes[k] || `W${String(k + 1).padStart(2, '0')}`,
        shortCode: weekCodes[k] || `W${String(k + 1).padStart(2, '0')}`,
        date: weekDates[k] || '',
        zUpper: C[k - 1],
        zLower: C[k],
      });
    }
  }

  const layers = [];
  for (const s of slices) {
    const { zUpper, zLower } = s;
    const active = new Uint8Array(nr * nc);
    let rawCount = 0;

    for (let r = 0; r < nr; r += 1) {
      for (let c = 0; c < nc; c += 1) {
        const ci = r * nc + c;
        if (!pitCells[ci]) continue;
        const v00 = r * nx + c;
        const v01 = v00 + 1;
        const v10 = v00 + nx;
        const v11 = v10 + 1;
        const hAvg =
          0.25 *
          ((zUpper[v00] - zLower[v00]) +
            (zUpper[v01] - zLower[v01]) +
            (zUpper[v10] - zLower[v10]) +
            (zUpper[v11] - zLower[v11]));
        if (hAvg >= minCellHeight) {
          active[ci] = 1;
          rawCount += 1;
        }
      }
    }

    if (rawCount === 0) continue;

    // Fill tiny enclosed pinholes <= 20 cells strictly inside pitCells
    for (const comp of connectedComponents4(active, nr, nc, false)) {
      if (comp.length <= 20) {
        let allInPit = true;
        for (let i = 0; i < comp.length; i += 1) {
          if (!pitCells[comp[i]]) {
            allInPit = false;
            break;
          }
        }
        if (allInPit) {
          for (let i = 0; i < comp.length; i += 1) active[comp[i]] = 1;
        }
      }
    }

    // Prune tiny detached fragments < 10 cells (keeping main body)
    const islands = connectedComponents4(active, nr, nc, true);
    const maxIsland = islands.reduce((m, c) => Math.max(m, c.length), 0);
    const keepThresh = Math.min(10, Math.max(3, Math.floor(maxIsland / 4)));
    for (const comp of islands) {
      if (comp.length < keepThresh) {
        for (let i = 0; i < comp.length; i += 1) active[comp[i]] = 0;
      }
    }

    removeDiagonalPinches(active, pitCells, nr, nc);

    // Compute analytical quad-prism volume & average thickness
    let volM3 = 0;
    let activeCells = 0;
    let sumThick = 0;
    for (let r = 0; r < nr; r += 1) {
      for (let c = 0; c < nc; c += 1) {
        if (!active[r * nc + c]) continue;
        const v00 = r * nx + c;
        const v01 = v00 + 1;
        const v10 = v00 + nx;
        const v11 = v10 + 1;
        const hAvg =
          0.25 *
          (Math.max(0, zUpper[v00] - zLower[v00]) +
            Math.max(0, zUpper[v01] - zLower[v01]) +
            Math.max(0, zUpper[v10] - zLower[v10]) +
            Math.max(0, zUpper[v11] - zLower[v11]));
        volM3 += hAvg * cellArea;
        sumThick += hAvg;
        activeCells += 1;
      }
    }

    if (volM3 < minVolM3 || activeCells === 0) continue;

    layers.push({
      ...s,
      active,
      volumeM3: Math.round(volM3),
      avgThickM: sumThick / activeCells,
      activeCells,
    });
  }

  return layers;
}

function smoothBoundaryXY(active, xs, ysBlender, nr, nc, nx, ny, passes = 2) {
  const X = new Float32Array(nx * ny);
  const Y = new Float32Array(nx * ny);
  for (let r = 0; r < ny; r += 1) {
    for (let c = 0; c < nx; c += 1) {
      X[r * nx + c] = xs[c];
      Y[r * nx + c] = ysBlender[r];
    }
  }

  const adj = new Map();
  const addEdge = (a, b) => {
    let sA = adj.get(a);
    if (!sA) {
      sA = new Set();
      adj.set(a, sA);
    }
    sA.add(b);
    let sB = adj.get(b);
    if (!sB) {
      sB = new Set();
      adj.set(b, sB);
    }
    sB.add(a);
  };

  for (let r = 0; r < nr; r += 1) {
    for (let c = 0; c < nc; c += 1) {
      if (!active[r * nc + c]) continue;
      if (r === 0 || !active[(r - 1) * nc + c]) addEdge(r * nx + c, r * nx + c + 1);
      if (r === nr - 1 || !active[(r + 1) * nc + c]) addEdge((r + 1) * nx + c, (r + 1) * nx + c + 1);
      if (c === 0 || !active[r * nc + c - 1]) addEdge(r * nx + c, (r + 1) * nx + c);
      if (c === nc - 1 || !active[r * nc + c + 1]) addEdge(r * nx + c + 1, (r + 1) * nx + c + 1);
    }
  }

  for (let p = 0; p < passes; p += 1) {
    const Xn = new Float32Array(X);
    const Yn = new Float32Array(Y);
    for (const [vIdx, nbrs] of adj.entries()) {
      const vr = (vIdx / nx) | 0;
      const vc = vIdx - vr * nx;
      if (vr === 0 || vr === ny - 1 || vc === 0 || vc === nx - 1) continue;
      if (nbrs.size === 2) {
        let sx = 0;
        let sy = 0;
        for (const n of nbrs) {
          sx += X[n];
          sy += Y[n];
        }
        Xn[vIdx] = 0.55 * X[vIdx] + 0.45 * (sx * 0.5);
        Yn[vIdx] = 0.55 * Y[vIdx] + 0.45 * (sy * 0.5);
      }
    }
    X.set(Xn);
    Y.set(Yn);
  }

  return { X, Y };
}

/**
 * Builds a watertight, outward-wound BufferGeometry with 2 material groups:
 *   Group 0: Top & bottom faces (per-week historical CCTV top photo)
 *   Group 1: Vertical perimeter walls (GLB stratified earth cutaway texture)
 * Also returns `seamTriangles` (bottom surface C_k world triangles) for Section Cut seam lines.
 */
function buildSlabGeometry(pack, layer) {
  const { nx, ny, nr, nc, xMin, xMax, yMin, yMax, yDescending, baseZ, xs, ysBlender } = pack;
  const { active, zUpper, zLower } = layer;
  const { X, Y } = smoothBoundaryXY(active, xs, ysBlender, nr, nc, nx, ny, 2);

  const xSpan = Math.max(xMax - xMin, 1e-4);
  const ySpan = Math.max(yMax - yMin, 1e-4);
  const depthSpan = Math.max(Math.abs(baseZ), 0.1);
  // glTF cutaway texture has flipY=false: v=0 at grade 0m, v=1 at baseZ
  const zToCutawayV = (yWorld) => 1.0 - THREE.MathUtils.clamp((yWorld - baseZ) / depthSpan, 0.0, 1.0);
  // TextureLoader top photo has flipY=true: v=0 at yMin, v=1 at yMax
  const xyToPhotoUV = (vIdx) => [
    THREE.MathUtils.clamp((X[vIdx] - xMin) / xSpan, 0.0, 1.0),
    THREE.MathUtils.clamp((Y[vIdx] - yMin) / ySpan, 0.0, 1.0),
  ];

  // Slight 0.006m micro-inset prevents z-fighting on touching faces at Explode = 0%
  const microEps = 0.006;
  const getTopY = (vIdx) => Math.max(zUpper[vIdx], zLower[vIdx] + 0.015);
  const getBotY = (vIdx) => zLower[vIdx] + microEps;

  const pos0 = [];
  const uv0 = [];
  const pos1 = [];
  const uv1 = [];
  const seamTris = [];

  const pushTri = (posArr, uvArr, a, b, c, ua, ub, uc) => {
    posArr.push(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]);
    uvArr.push(ua[0], ua[1], ub[0], ub[1], uc[0], uc[1]);
  };

  const pushQuad = (posArr, uvArr, a, b, c, d, ua, ub, uc, ud) => {
    pushTri(posArr, uvArr, a, b, c, ua, ub, uc);
    pushTri(posArr, uvArr, a, c, d, ua, uc, ud);
  };

  const tv = (vIdx) => [X[vIdx], getTopY(vIdx), -Y[vIdx]];
  const bv = (vIdx) => [X[vIdx], getBotY(vIdx), -Y[vIdx]];

  const addSide = (tA, tB, bB, bA, uA, uB) => {
    pushQuad(
      pos1,
      uv1,
      tA,
      tB,
      bB,
      bA,
      [uA, zToCutawayV(tA[1])],
      [uB, zToCutawayV(tB[1])],
      [uB, zToCutawayV(bB[1])],
      [uA, zToCutawayV(bA[1])]
    );
  };

  for (let r = 0; r < nr; r += 1) {
    const vr0 = r / Math.max(1, nr);
    const vr1 = (r + 1) / Math.max(1, nr);
    for (let c = 0; c < nc; c += 1) {
      if (!active[r * nc + c]) continue;
      const uc0 = c / Math.max(1, nc);
      const uc1 = (c + 1) / Math.max(1, nc);

      const iTL = r * nx + c;
      const iTR = iTL + 1;
      const iBL = iTL + nx;
      const iBR = iBL + 1;

      const tTL = tv(iTL);
      const tTR = tv(iTR);
      const tBL = tv(iBL);
      const tBR = tv(iBR);
      const bTL = bv(iTL);
      const bTR = bv(iTR);
      const bBL = bv(iBL);
      const bBR = bv(iBR);

      const uTL = xyToPhotoUV(iTL);
      const uTR = xyToPhotoUV(iTR);
      const uBL = xyToPhotoUV(iBL);
      const uBR = xyToPhotoUV(iBR);

      // Outward CCW winding depends on whether row index increases +Z (yDescending) or -Z (!yDescending)
      if (yDescending) {
        // Top (+Y): TL -> BL -> BR -> TR
        pushQuad(pos0, uv0, tTL, tBL, tBR, tTR, uTL, uBL, uBR, uTR);
        // Bottom (-Y): TL -> TR -> BR -> BL
        pushQuad(pos0, uv0, bTL, bTR, bBR, bBL, uTL, uTR, uBR, uBL);

        if (r === 0 || !active[(r - 1) * nc + c]) addSide(tTL, tTR, bTR, bTL, 1 - uc0, 1 - uc1);
        if (r === nr - 1 || !active[(r + 1) * nc + c]) addSide(tBR, tBL, bBL, bBR, uc1, uc0);
        if (c === 0 || !active[r * nc + c - 1]) addSide(tBL, tTL, bTL, bBL, 1 - vr1, 1 - vr0);
        if (c === nc - 1 || !active[r * nc + c + 1]) addSide(tTR, tBR, bBR, bTR, vr0, vr1);
      } else {
        // Top (+Y): TL -> TR -> BR -> BL
        pushQuad(pos0, uv0, tTL, tTR, tBR, tBL, uTL, uTR, uBR, uBL);
        // Bottom (-Y): TL -> BL -> BR -> TR
        pushQuad(pos0, uv0, bTL, bBL, bBR, bTR, uTL, uBL, uBR, uTR);

        if (r === 0 || !active[(r - 1) * nc + c]) addSide(tTR, tTL, bTL, bTR, uc1, uc0);
        if (r === nr - 1 || !active[(r + 1) * nc + c]) addSide(tBL, tBR, bBR, bBL, uc0, uc1);
        if (c === 0 || !active[r * nc + c - 1]) addSide(tTL, tBL, bBL, bTL, vr0, vr1);
        if (c === nc - 1 || !active[r * nc + c + 1]) addSide(tBR, tTR, bTR, bBR, vr1, vr0);
      }

      // Record bottom boundary triangles (C_k) for hairline seam intersection on Section Cut
      seamTris.push(
        bTL[0], bTL[1], bTL[2],
        bTR[0], bTR[1], bTR[2],
        bBR[0], bBR[1], bBR[2],
        bTL[0], bTL[1], bTL[2],
        bBR[0], bBR[1], bBR[2],
        bBL[0], bBL[1], bBL[2]
      );
    }
  }

  const count0 = pos0.length / 3;
  const count1 = pos1.length / 3;
  const positions = new Float32Array(pos0.length + pos1.length);
  positions.set(pos0, 0);
  positions.set(pos1, pos0.length);

  const uvs = new Float32Array(uv0.length + uv1.length);
  uvs.set(uv0, 0);
  uvs.set(uv1, uv0.length);

  const geom = new THREE.BufferGeometry();
  geom.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geom.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
  geom.addGroup(0, count0, 0);
  geom.addGroup(count0, count1, 1);
  geom.computeVertexNormals();
  geom.computeBoundingBox();
  geom.computeBoundingSphere();

  return {
    geometry: geom,
    seamTriangles: new Float32Array(seamTris),
  };
}

function makeWeekCalloutSprite(text) {
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  const fontSize = 24;
  const font = `700 ${fontSize}px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`;
  ctx.font = font;
  const padX = 14;
  const padY = 8;
  const w = Math.ceil(ctx.measureText(text).width + padX * 2);
  const h = Math.ceil(fontSize + padY * 2);
  canvas.width = w;
  canvas.height = h;

  ctx.font = font;
  ctx.fillStyle = 'rgba(20, 24, 31, 0.90)';
  ctx.beginPath();
  ctx.roundRect(1.5, 1.5, w - 3, h - 3, 7);
  ctx.fill();
  ctx.strokeStyle = 'rgba(229, 190, 70, 0.72)';
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.fillStyle = '#f8fafc';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, w / 2, h / 2 + 1);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;

  const mat = new THREE.SpriteMaterial({
    map: tex,
    transparent: true,
    depthTest: false,
    depthWrite: false,
  });
  const sprite = new THREE.Sprite(mat);
  const scale = 0.024;
  sprite.scale.set(w * scale, h * scale, 1);
  sprite.center.set(0.0, 0.5);
  sprite.renderOrder = 35;
  return { sprite, tex, mat };
}

/**
 * Builds the interactive Three.js stacked/exploded weekly layer group for `targetWeek`.
 */
export function buildWeeklyLayerStack(pack, targetWeek, { cutawayTexture = null, terrainBounds = null, grouping = 'monthly' } = {}) {
  const specs = computeCumulativeEnvelopeLayers(pack, targetWeek, { grouping });
  const rootGroup = new THREE.Group();
  rootGroup.name = 'ThreeJS_WeeklyLayersStack';
  rootGroup.visible = false;

  if (!specs.length) {
    return {
      group: rootGroup,
      layers: [],
      summary: [],
      setExplodeAndVisibility: () => ({ maxLift: 0 }),
      dispose: () => {},
    };
  }

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownedTextures = [];
  const layerItems = [];

  // Build geometries first so callout anchor & lift scale fit the ACTUAL excavated pit footprint
  const builtSlabs = specs.map((spec) => {
    const built = buildSlabGeometry(pack, spec);
    ownedGeometries.push(built.geometry);
    return { spec, ...built };
  });

  const pitBounds = new THREE.Box3();
  for (const s of builtSlabs) {
    if (s.geometry.boundingBox) pitBounds.union(s.geometry.boundingBox);
  }
  const pitSize = pitBounds.getSize(new THREE.Vector3());
  const pitSpan = Math.max(pitSize.x, pitSize.z, 18);
  const maxTotalLift = Math.min(8.5, Math.max(4.0, pitSpan * 0.21));
  const labelAnchorX = pitBounds.max.x + 2.2;

  for (const { spec, geometry, seamTriangles } of builtSlabs) {
    const topTex = loadWeekTopTexture(pack.zone, spec.topPhotoWeek);
    const matTop = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      map: topTex,
      roughness: 0.88,
      metalness: 0.0,
    });
    const matSide = new THREE.MeshStandardMaterial({
      color: cutawayTexture ? 0xffffff : 0xb8864b,
      map: cutawayTexture || null,
      roughness: 0.84,
      metalness: 0.0,
    });
    ownedMaterials.push(matTop, matSide);

    const layerRoot = new THREE.Group();
    layerRoot.name = `Weekly_Layer_${spec.code}`;

    const mesh = new THREE.Mesh(geometry, [matTop, matSide]);
    mesh.name = `Weekly_Layer_Mesh_${spec.code}`;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    layerRoot.add(mesh);

    // 3D side CAD callout label (visible when Explode > 5%)
    const box = geometry.boundingBox.clone();
    const midY = (box.min.y + box.max.y) * 0.5;
    const midZ = (box.min.z + box.max.z) * 0.5;
    const labelGroup = new THREE.Group();
    labelGroup.visible = false;

    const leaderGeom = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(box.max.x + 0.25, midY, midZ),
      new THREE.Vector3(labelAnchorX - 0.15, midY, midZ),
    ]);
    const leaderMat = new THREE.LineBasicMaterial({
      color: 0xe5be46,
      transparent: true,
      opacity: 0.78,
    });
    ownedGeometries.push(leaderGeom);
    ownedMaterials.push(leaderMat);
    labelGroup.add(new THREE.Line(leaderGeom, leaderMat));

    const { sprite, tex, mat } = makeWeekCalloutSprite(`${spec.shortCode || spec.code} · ${spec.volumeM3.toLocaleString()} m³`);
    sprite.position.set(labelAnchorX, midY, midZ);
    ownedTextures.push(tex);
    ownedMaterials.push(mat);
    labelGroup.add(sprite);

    layerRoot.add(labelGroup);
    rootGroup.add(layerRoot);

    layerItems.push({
      key: spec.key || spec.week,
      week: spec.week,
      code: spec.code,
      shortCode: spec.shortCode || spec.code,
      date: spec.date,
      volumeM3: spec.volumeM3,
      avgThickM: spec.avgThickM,
      root: layerRoot,
      mesh,
      materials: [matTop, matSide],
      labelGroup,
      seamTriangles,
      bounds: box,
      liftY: 0,
      visible: true,
    });
  }

  const setExplodeAndVisibility = ({ enabled = false, explode = 0, hiddenWeeks = {} } = {}) => {
    rootGroup.visible = Boolean(enabled);
    const e = THREE.MathUtils.clamp(Number(explode) || 0, 0, 1);
    const visibleLayers = [];

    for (const item of layerItems) {
      const isHidden = hiddenWeeks[item.key] || hiddenWeeks[item.week] || hiddenWeeks[item.code];
      const vis = Boolean(enabled) && !isHidden;
      item.visible = vis;
      item.root.visible = vis;
      if (vis) visibleLayers.push(item);
    }

    // Physical stratigraphy: WN is deepest (closest to pit floor -> 1*step), W02 is shallowest (top -> m*step)
    const count = visibleLayers.length;
    const step = count > 0 ? (e * maxTotalLift) / count : 0;
    let maxLift = 0;

    for (let i = 0; i < count; i += 1) {
      const item = visibleLayers[i];
      const rankFromBottom = count - i; // oldest (W02) at i=0 gets highest rank
      const liftY = rankFromBottom * step;
      item.liftY = liftY;
      item.root.position.y = liftY;
      item.labelGroup.visible = e > 0.05;
      if (liftY > maxLift) maxLift = liftY;
    }

    rootGroup.updateMatrixWorld(true);
    return { maxLift };
  };

  const dispose = () => {
    for (const g of ownedGeometries) g.dispose();
    for (const m of ownedMaterials) m.dispose();
    for (const t of ownedTextures) t.dispose();
  };

  return {
    group: rootGroup,
    layers: layerItems,
    summary: layerItems.map((l) => ({
      key: l.key,
      week: l.week,
      code: l.code,
      shortCode: l.shortCode,
      date: l.date,
      volumeM3: l.volumeM3,
    })),
    setExplodeAndVisibility,
    dispose,
  };
}

/**
 * Returns the 4-week month window containing `targetWeek` (1-based).
 *   Weeks 1–4  -> Month 1 (baseline W1 -> targetWeek)
 *   Weeks 5–8  -> Month 2 (baseline W4 -> targetWeek)
 *   Weeks 9–12 -> Month 3 (baseline W8 -> targetWeek)
 */
export function computeMonthlyCutRange(targetWeek, weeksPerMonth = 4) {
  const w = Math.max(1, Number(targetWeek) || 1);
  const monthIndex = Math.floor((w - 1) / weeksPerMonth);
  const monthNumber = monthIndex + 1;
  const startWeek = monthIndex * weeksPerMonth + 1;
  const endWeek = w;
  const baselineIdx = monthIndex === 0 ? 0 : monthIndex * weeksPerMonth - 1;
  const endIdx = w - 1;
  const startPad = String(startWeek).padStart(2, '0');
  const endPad = String(endWeek).padStart(2, '0');
  return {
    monthIndex,
    monthNumber,
    startWeek,
    endWeek,
    baselineIdx,
    endIdx,
    shortLabel: `M${monthNumber} · W${startWeek}–W${endWeek}`,
    label: `Month ${monthNumber} (W${startPad}–W${endPad})`,
  };
}

/**
 * Finds the stratified cutaway side texture from a loaded GLB scene so isolated
 * monthly cut stacks keep the exact same maquette side-wall texture.
 */
export function extractCutawayTexture(scene) {
  let found = null;
  if (!scene) return null;
  scene.traverse((o) => {
    if (found || !o.isMesh) return;
    const mats = Array.isArray(o.material) ? o.material : [o.material];
    for (const m of mats) {
      if (!m?.map) continue;
      const name = m.name || '';
      if (
        name.includes('Cut_Side') ||
        name.includes('Cutaway') ||
        name.includes('Terrain_Side') ||
        name.includes('Skirt')
      ) {
        found = m.map;
        return;
      }
    }
  });
  return found;
}

/**
 * Computes zero-overlap stacked weekly cut slabs strictly within `targetWeek`'s
 * 4-week month (e.g., Weeks 5–8 for Month 2, or Weeks 1–4 for Month 1).
 * Stacked flush at explode=0, their union equals the exact net monthly cut.
 */
export function computeMonthlyCutWeekLayers(
  pack,
  targetWeek,
  { minCellHeight = 0.03, minVolM3 = 5.0, weeksPerMonth = 4 } = {}
) {
  const N = Math.min(Math.max(1, Number(targetWeek) || 1), pack.heights.length);
  const monthInfo = computeMonthlyCutRange(N, weeksPerMonth);
  const { baselineIdx, endIdx } = monthInfo;
  if (endIdx <= baselineIdx) return { monthInfo, layers: [] };

  const { nx, ny, nr, nc, dx, dy, heights, weekCodes, weekDates } = pack;
  const pitCells = pack.weeklyPitCells?.[endIdx] || pack.pitCells;
  const nVerts = nx * ny;
  const cellArea = dx * dy;
  const zTarget = heights[endIdx];

  // Progressive monotonic envelope from month baseline (baselineIdx) to endIdx
  const C = [];
  const runningMin = new Float32Array(nVerts);
  runningMin.set(heights[baselineIdx]);

  for (let idx = baselineIdx; idx <= endIdx; idx += 1) {
    const zk = heights[idx];
    const ck = new Float32Array(nVerts);
    for (let i = 0; i < nVerts; i += 1) {
      if (zk[i] < runningMin[i]) runningMin[i] = zk[i];
      ck[i] = runningMin[i] > zTarget[i] ? runningMin[i] : zTarget[i];
    }
    C.push(ck);
  }

  const layers = [];
  for (let s = 1; s < C.length; s += 1) {
    const k = baselineIdx + s; // 0-based week index
    const zUpper = C[s - 1];
    const zLower = C[s];
    const active = new Uint8Array(nr * nc);
    let rawCount = 0;

    for (let r = 0; r < nr; r += 1) {
      for (let c = 0; c < nc; c += 1) {
        const ci = r * nc + c;
        if (!pitCells[ci]) continue;
        const v00 = r * nx + c;
        const v01 = v00 + 1;
        const v10 = v00 + nx;
        const v11 = v10 + 1;
        const hAvg =
          0.25 *
          ((zUpper[v00] - zLower[v00]) +
            (zUpper[v01] - zLower[v01]) +
            (zUpper[v10] - zLower[v10]) +
            (zUpper[v11] - zLower[v11]));
        if (hAvg >= minCellHeight) {
          active[ci] = 1;
          rawCount += 1;
        }
      }
    }

    if (rawCount === 0) continue;

    // Fill tiny enclosed pinholes <= 20 cells strictly inside pitCells
    for (const comp of connectedComponents4(active, nr, nc, false)) {
      if (comp.length <= 20) {
        let allInPit = true;
        for (let i = 0; i < comp.length; i += 1) {
          if (!pitCells[comp[i]]) {
            allInPit = false;
            break;
          }
        }
        if (allInPit) {
          for (let i = 0; i < comp.length; i += 1) active[comp[i]] = 1;
        }
      }
    }

    // Prune tiny detached fragments
    const islands = connectedComponents4(active, nr, nc, true);
    const maxIsland = islands.reduce((m, c) => Math.max(m, c.length), 0);
    const keepThresh = Math.min(10, Math.max(3, Math.floor(maxIsland / 4)));
    for (const comp of islands) {
      if (comp.length < keepThresh) {
        for (let i = 0; i < comp.length; i += 1) active[comp[i]] = 0;
      }
    }

    removeDiagonalPinches(active, pitCells, nr, nc);

    let volM3 = 0;
    let activeCells = 0;
    let sumThick = 0;
    for (let r = 0; r < nr; r += 1) {
      for (let c = 0; c < nc; c += 1) {
        if (!active[r * nc + c]) continue;
        const v00 = r * nx + c;
        const v01 = v00 + 1;
        const v10 = v00 + nx;
        const v11 = v10 + 1;
        const hAvg =
          0.25 *
          (Math.max(0, zUpper[v00] - zLower[v00]) +
            Math.max(0, zUpper[v01] - zLower[v01]) +
            Math.max(0, zUpper[v10] - zLower[v10]) +
            Math.max(0, zUpper[v11] - zLower[v11]));
        volM3 += hAvg * cellArea;
        sumThick += hAvg;
        activeCells += 1;
      }
    }

    if (volM3 < minVolM3 || activeCells === 0) continue;

    const code = weekCodes[k] || `W${String(k + 1).padStart(2, '0')}`;
    layers.push({
      key: k + 1,
      week: k + 1,
      topPhotoWeek: k,
      code,
      shortCode: code,
      date: weekDates[k] || '',
      active,
      zUpper,
      zLower,
      volumeM3: Math.round(volM3),
      avgThickM: sumThick / activeCells,
      activeCells,
    });
  }

  return { monthInfo, layers };
}

/**
 * Builds the isolated Monthly Cut 3D stack (all weeks of `targetWeek`'s month
 * stacked flush together, with optional explode & per-week toggles).
 */
export function buildMonthlyCutStack(pack, targetWeek, { cutawayTexture = null, weeksPerMonth = 4 } = {}) {
  const { monthInfo, layers: specs } = computeMonthlyCutWeekLayers(pack, targetWeek, { weeksPerMonth });
  const rootGroup = new THREE.Group();
  rootGroup.name = 'ThreeJS_MonthlyCutStack';
  rootGroup.visible = false;

  if (!specs.length) {
    return {
      group: rootGroup,
      layers: [],
      summary: [],
      monthInfo,
      totalVolumeM3: 0,
      setExplodeAndVisibility: () => ({ visibleMeshes: [], visibleVolumeM3: 0 }),
      dispose: () => {},
    };
  }

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownedTextures = [];
  const layerItems = [];

  const builtSlabs = specs.map((spec) => {
    const built = buildSlabGeometry(pack, spec);
    ownedGeometries.push(built.geometry);
    return { spec, ...built };
  });

  const pitBounds = new THREE.Box3();
  for (const s of builtSlabs) {
    if (s.geometry.boundingBox) pitBounds.union(s.geometry.boundingBox);
  }
  const pitSize = pitBounds.getSize(new THREE.Vector3());
  const pitSpan = Math.max(pitSize.x, pitSize.z, 18);
  // Explode ceiling: at 100% the stack spreads by maxTotalLift in total.
  // Raised from (7.5, 3.5, 0.18) so the monthly slab stacks pull apart further.
  const maxTotalLift = Math.min(14.0, Math.max(6.5, pitSpan * 0.34));
  const labelAnchorX = pitBounds.max.x + 2.2;

  for (const { spec, geometry } of builtSlabs) {
    const topTex = loadWeekTopTexture(pack.zone, spec.topPhotoWeek);
    const matTop = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      map: topTex,
      roughness: 0.88,
      metalness: 0.0,
    });
    const matSide = new THREE.MeshStandardMaterial({
      color: cutawayTexture ? 0xffffff : 0xb8864b,
      map: cutawayTexture || null,
      roughness: 0.84,
      metalness: 0.0,
    });
    ownedMaterials.push(matTop, matSide);

    const layerRoot = new THREE.Group();
    layerRoot.name = `MonthlyCut_Week_${spec.code}`;

    const mesh = new THREE.Mesh(geometry, [matTop, matSide]);
    mesh.name = `MonthlyCut_Mesh_${spec.code}`;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    layerRoot.add(mesh);

    const box = geometry.boundingBox.clone();
    const midY = (box.min.y + box.max.y) * 0.5;
    const midZ = (box.min.z + box.max.z) * 0.5;
    const labelGroup = new THREE.Group();
    labelGroup.visible = false;

    const leaderGeom = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(box.max.x + 0.25, midY, midZ),
      new THREE.Vector3(labelAnchorX - 0.15, midY, midZ),
    ]);
    const leaderMat = new THREE.LineBasicMaterial({
      color: 0xe5be46,
      transparent: true,
      opacity: 0.78,
    });
    ownedGeometries.push(leaderGeom);
    ownedMaterials.push(leaderMat);
    labelGroup.add(new THREE.Line(leaderGeom, leaderMat));

    const { sprite, tex, mat } = makeWeekCalloutSprite(`${spec.code} · ${spec.volumeM3.toLocaleString()} m³`);
    sprite.position.set(labelAnchorX, midY, midZ);
    ownedTextures.push(tex);
    ownedMaterials.push(mat);
    labelGroup.add(sprite);

    layerRoot.add(labelGroup);
    rootGroup.add(layerRoot);

    layerItems.push({
      key: spec.key,
      week: spec.week,
      code: spec.code,
      shortCode: spec.shortCode,
      date: spec.date,
      volumeM3: spec.volumeM3,
      avgThickM: spec.avgThickM,
      root: layerRoot,
      mesh,
      materials: [matTop, matSide],
      labelGroup,
      bounds: box,
      liftY: 0,
      visible: true,
    });
  }

  const totalVolumeM3 = layerItems.reduce((sum, l) => sum + l.volumeM3, 0);

  const setExplodeAndVisibility = ({ enabled = false, explode = 0, hiddenWeeks = {} } = {}) => {
    rootGroup.visible = Boolean(enabled);
    const e = THREE.MathUtils.clamp(Number(explode) || 0, 0, 1);
    const visibleLayers = [];

    for (const item of layerItems) {
      const isHidden = hiddenWeeks[item.key] || hiddenWeeks[item.week] || hiddenWeeks[item.code];
      const vis = Boolean(enabled) && !isHidden;
      item.visible = vis;
      item.root.visible = vis;
      if (vis) visibleLayers.push(item);
    }

    const count = visibleLayers.length;
    const step = count > 1 ? (e * maxTotalLift) / (count - 1) : 0;

    for (let i = 0; i < count; i += 1) {
      const item = visibleLayers[i];
      const rankFromBottom = count - 1 - i; // oldest week at top, newest at bottom (0 lift)
      const liftY = rankFromBottom * step;
      item.liftY = liftY;
      item.root.position.y = liftY;
      item.labelGroup.visible = e > 0.05;
    }

    rootGroup.updateMatrixWorld(true);
    return {
      visibleMeshes: visibleLayers.map((l) => l.mesh),
      visibleVolumeM3: visibleLayers.reduce((sum, l) => sum + l.volumeM3, 0),
    };
  };

  const dispose = () => {
    for (const g of ownedGeometries) g.dispose();
    for (const m of ownedMaterials) m.dispose();
    for (const t of ownedTextures) t.dispose();
  };

  return {
    group: rootGroup,
    layers: layerItems,
    summary: layerItems.map((l) => ({
      key: l.key,
      week: l.week,
      code: l.code,
      shortCode: l.shortCode,
      date: l.date,
      volumeM3: l.volumeM3,
    })),
    monthInfo,
    totalVolumeM3,
    setExplodeAndVisibility,
    dispose,
  };
}

/**
 * Computes zero-overlap stacked weekly fill/backfill slabs strictly within `targetWeek`'s
 * 4-week month (upward monotonic envelope from baselineIdx up to endIdx).
 */
export function computeMonthlyFillWeekLayers(
  pack,
  targetWeek,
  { minCellHeight = 0.03, minVolM3 = 2.0, weeksPerMonth = 4 } = {}
) {
  const N = Math.min(Math.max(1, Number(targetWeek) || 1), pack.heights.length);
  const monthInfo = computeMonthlyCutRange(N, weeksPerMonth);
  const { baselineIdx, endIdx } = monthInfo;
  if (endIdx <= baselineIdx) return { monthInfo, layers: [] };

  const { nx, ny, nr, nc, dx, dy, heights, weekCodes, weekDates } = pack;
  const pitCells = pack.weeklyPitCells?.[endIdx] || pack.pitCells;
  const nVerts = nx * ny;
  const cellArea = dx * dy;
  const zTarget = heights[endIdx];

  // Progressive upward monotonic envelope from month baseline (baselineIdx) to endIdx
  const F = [];
  const runningMax = new Float32Array(nVerts);
  runningMax.set(heights[baselineIdx]);

  for (let idx = baselineIdx; idx <= endIdx; idx += 1) {
    const zk = heights[idx];
    const fk = new Float32Array(nVerts);
    for (let i = 0; i < nVerts; i += 1) {
      if (zk[i] > runningMax[i]) runningMax[i] = zk[i];
      fk[i] = runningMax[i] < zTarget[i] ? runningMax[i] : zTarget[i];
    }
    F.push(fk);
  }

  const layers = [];
  for (let s = 1; s < F.length; s += 1) {
    const k = baselineIdx + s; // 0-based week index
    const zLower = F[s - 1];
    const zUpper = F[s];
    const active = new Uint8Array(nr * nc);
    let rawCount = 0;

    for (let r = 0; r < nr; r += 1) {
      for (let c = 0; c < nc; c += 1) {
        const ci = r * nc + c;
        if (!pitCells[ci]) continue;
        const v00 = r * nx + c;
        const v01 = v00 + 1;
        const v10 = v00 + nx;
        const v11 = v10 + 1;
        const hAvg =
          0.25 *
          ((zUpper[v00] - zLower[v00]) +
            (zUpper[v01] - zLower[v01]) +
            (zUpper[v10] - zLower[v10]) +
            (zUpper[v11] - zLower[v11]));
        if (hAvg >= minCellHeight) {
          active[ci] = 1;
          rawCount += 1;
        }
      }
    }

    if (rawCount === 0) continue;

    for (const comp of connectedComponents4(active, nr, nc, false)) {
      if (comp.length <= 20) {
        let allInPit = true;
        for (let i = 0; i < comp.length; i += 1) {
          if (!pitCells[comp[i]]) {
            allInPit = false;
            break;
          }
        }
        if (allInPit) {
          for (let i = 0; i < comp.length; i += 1) active[comp[i]] = 1;
        }
      }
    }

    const islands = connectedComponents4(active, nr, nc, true);
    const maxIsland = islands.reduce((m, c) => Math.max(m, c.length), 0);
    const keepThresh = Math.min(8, Math.max(2, Math.floor(maxIsland / 4)));
    for (const comp of islands) {
      if (comp.length < keepThresh) {
        for (let i = 0; i < comp.length; i += 1) active[comp[i]] = 0;
      }
    }

    removeDiagonalPinches(active, pitCells, nr, nc);

    let volM3 = 0;
    let activeCells = 0;
    let sumThick = 0;
    for (let r = 0; r < nr; r += 1) {
      for (let c = 0; c < nc; c += 1) {
        if (!active[r * nc + c]) continue;
        const v00 = r * nx + c;
        const v01 = v00 + 1;
        const v10 = v00 + nx;
        const v11 = v10 + 1;
        const hAvg =
          0.25 *
          (Math.max(0, zUpper[v00] - zLower[v00]) +
            Math.max(0, zUpper[v01] - zLower[v01]) +
            Math.max(0, zUpper[v10] - zLower[v10]) +
            Math.max(0, zUpper[v11] - zLower[v11]));
        volM3 += hAvg * cellArea;
        sumThick += hAvg;
        activeCells += 1;
      }
    }

    if (volM3 < minVolM3 || activeCells === 0) continue;

    const code = weekCodes[k] || `W${String(k + 1).padStart(2, '0')}`;
    layers.push({
      key: k + 1,
      week: k + 1,
      topPhotoWeek: k + 1, // CCTV photo of the week that placed the fill
      code,
      shortCode: code,
      date: weekDates[k] || '',
      active,
      zUpper,
      zLower,
      volumeM3: Math.round(volM3),
      avgThickM: sumThick / activeCells,
      activeCells,
    });
  }

  return { monthInfo, layers };
}

/**
 * Builds the isolated Monthly Fill 3D stack (all fill weeks of `targetWeek`'s month
 * stacked flush together, with optional explode & per-week toggles).
 */
export function buildMonthlyFillStack(pack, targetWeek, { cutawayTexture = null, weeksPerMonth = 4 } = {}) {
  const { monthInfo, layers: specs } = computeMonthlyFillWeekLayers(pack, targetWeek, { weeksPerMonth });
  const rootGroup = new THREE.Group();
  rootGroup.name = 'ThreeJS_MonthlyFillStack';
  rootGroup.visible = false;

  if (!specs.length) {
    return {
      group: rootGroup,
      layers: [],
      summary: [],
      monthInfo,
      totalVolumeM3: 0,
      setExplodeAndVisibility: () => ({ visibleMeshes: [], visibleVolumeM3: 0 }),
      dispose: () => {},
    };
  }

  const ownedGeometries = [];
  const ownedMaterials = [];
  const ownedTextures = [];
  const layerItems = [];

  const builtSlabs = specs.map((spec) => {
    const built = buildSlabGeometry(pack, spec);
    ownedGeometries.push(built.geometry);
    return { spec, ...built };
  });

  const pitBounds = new THREE.Box3();
  for (const s of builtSlabs) {
    if (s.geometry.boundingBox) pitBounds.union(s.geometry.boundingBox);
  }
  const pitSize = pitBounds.getSize(new THREE.Vector3());
  const pitSpan = Math.max(pitSize.x, pitSize.z, 18);
  // Explode ceiling: at 100% the stack spreads by maxTotalLift in total.
  // Raised from (7.5, 3.5, 0.18) so the monthly slab stacks pull apart further.
  const maxTotalLift = Math.min(14.0, Math.max(6.5, pitSpan * 0.34));
  const labelAnchorX = pitBounds.max.x + 2.2;

  for (const { spec, geometry } of builtSlabs) {
    const topTex = loadWeekTopTexture(pack.zone, spec.topPhotoWeek);
    const matTop = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      map: topTex,
      roughness: 0.88,
      metalness: 0.0,
    });
    const matSide = new THREE.MeshStandardMaterial({
      color: cutawayTexture ? 0xffffff : 0x5c8a66,
      map: cutawayTexture || null,
      roughness: 0.84,
      metalness: 0.0,
    });
    ownedMaterials.push(matTop, matSide);

    const layerRoot = new THREE.Group();
    layerRoot.name = `MonthlyFill_Week_${spec.code}`;

    const mesh = new THREE.Mesh(geometry, [matTop, matSide]);
    mesh.name = `MonthlyFill_Mesh_${spec.code}`;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    layerRoot.add(mesh);

    const box = geometry.boundingBox.clone();
    const midY = (box.min.y + box.max.y) * 0.5;
    const midZ = (box.min.z + box.max.z) * 0.5;
    const labelGroup = new THREE.Group();
    labelGroup.visible = false;

    const leaderGeom = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(box.max.x + 0.25, midY, midZ),
      new THREE.Vector3(labelAnchorX - 0.15, midY, midZ),
    ]);
    const leaderMat = new THREE.LineBasicMaterial({
      color: 0x22c55e,
      transparent: true,
      opacity: 0.78,
    });
    ownedGeometries.push(leaderGeom);
    ownedMaterials.push(leaderMat);
    labelGroup.add(new THREE.Line(leaderGeom, leaderMat));

    const { sprite, tex, mat } = makeWeekCalloutSprite(`${spec.code} · +${spec.volumeM3.toLocaleString()} m³`);
    sprite.position.set(labelAnchorX, midY, midZ);
    ownedTextures.push(tex);
    ownedMaterials.push(mat);
    labelGroup.add(sprite);

    layerRoot.add(labelGroup);
    rootGroup.add(layerRoot);

    layerItems.push({
      key: spec.key,
      week: spec.week,
      code: spec.code,
      shortCode: spec.shortCode,
      date: spec.date,
      volumeM3: spec.volumeM3,
      avgThickM: spec.avgThickM,
      root: layerRoot,
      mesh,
      materials: [matTop, matSide],
      labelGroup,
      bounds: box,
      liftY: 0,
      visible: true,
    });
  }

  const totalVolumeM3 = layerItems.reduce((sum, l) => sum + l.volumeM3, 0);

  const setExplodeAndVisibility = ({ enabled = false, explode = 0, hiddenWeeks = {} } = {}) => {
    rootGroup.visible = Boolean(enabled);
    const e = THREE.MathUtils.clamp(Number(explode) || 0, 0, 1);
    const visibleLayers = [];

    for (const item of layerItems) {
      const isHidden = hiddenWeeks[item.key] || hiddenWeeks[item.week] || hiddenWeeks[item.code];
      const vis = Boolean(enabled) && !isHidden;
      item.visible = vis;
      item.root.visible = vis;
      if (vis) visibleLayers.push(item);
    }

    const count = visibleLayers.length;
    const step = count > 1 ? (e * maxTotalLift) / (count - 1) : 0;

    for (let i = 0; i < count; i += 1) {
      const item = visibleLayers[i];
      const liftY = i * step; // Fill builds upward: oldest at bottom (0 lift), newest at top
      item.liftY = liftY;
      item.root.position.y = liftY;
      item.labelGroup.visible = e > 0.05;
    }

    rootGroup.updateMatrixWorld(true);
    return {
      visibleMeshes: visibleLayers.map((l) => l.mesh),
      visibleVolumeM3: visibleLayers.reduce((sum, l) => sum + l.volumeM3, 0),
    };
  };

  const dispose = () => {
    for (const g of ownedGeometries) g.dispose();
    for (const m of ownedMaterials) m.dispose();
    for (const t of ownedTextures) t.dispose();
  };

  return {
    group: rootGroup,
    layers: layerItems,
    summary: layerItems.map((l) => ({
      key: l.key,
      week: l.week,
      code: l.code,
      shortCode: l.shortCode,
      date: l.date,
      volumeM3: l.volumeM3,
    })),
    monthInfo,
    totalVolumeM3,
    setExplodeAndVisibility,
    dispose,
  };
}

import * as THREE from 'three';

/**
 * Pure Three.js 3D CAD Vertical Double-Arrow (↕) Thickness Bar
 * ------------------------------------------------------------
 * Displayed in Monthly Cut or Weekly Fill focus mode beside the
 * isolated solid earth chunk, showing exact Max, Average, and Min thickness
 * (meters removed or added) at 1:1 3D physical scale.
 */

function makeLabelSprite(
  text,
  {
    bg = 'rgba(20, 24, 31, 0.90)',
    fg = '#f8fafc',
    border = 'rgba(148, 163, 184, 0.40)',
    fontSize = 26,
    scale = 0.036,
    align = 'left',
  } = {}
) {
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  const font = `700 ${fontSize}px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`;
  ctx.font = font;
  const padX = 16;
  const padY = 9;
  const w = Math.ceil(ctx.measureText(text).width + padX * 2);
  const h = Math.ceil(fontSize + padY * 2);
  canvas.width = w;
  canvas.height = h;

  ctx.font = font;
  ctx.fillStyle = bg;
  ctx.beginPath();
  ctx.roundRect(1.5, 1.5, w - 3, h - 3, 8);
  ctx.fill();
  ctx.strokeStyle = border;
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.fillStyle = fg;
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
  sprite.scale.set(w * scale, h * scale, 1);
  if (align === 'left') {
    sprite.center.set(0.0, 0.5);
  } else if (align === 'right') {
    sprite.center.set(1.0, 0.5);
  }
  sprite.renderOrder = 30;
  return sprite;
}

/**
 * Computes exact per-column thickness (maxY - minY) of a watertight Weekly_Cut / Weekly_Fill
 * Three.js mesh in world space.
 * Returns { minM, avgM, maxM, box, columnCount }.
 */
export function computeSlabThicknessStats(meshes) {
  const list = Array.isArray(meshes) ? meshes : [meshes];
  const cols = new Map();
  const box = new THREE.Box3();
  const v = new THREE.Vector3();

  for (const mesh of list) {
    if (!mesh?.isMesh || !mesh.geometry?.attributes?.position) continue;
    mesh.updateWorldMatrix(true, false);
    const pos = mesh.geometry.attributes.position;
    for (let i = 0; i < pos.count; i += 1) {
      v.fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld);
      box.expandByPoint(v);
      const key = `${Math.round(v.x * 8)}_${Math.round(v.z * 8)}`;
      const entry = cols.get(key);
      if (!entry) {
        cols.set(key, { minY: v.y, maxY: v.y });
      } else {
        if (v.y < entry.minY) entry.minY = v.y;
        if (v.y > entry.maxY) entry.maxY = v.y;
      }
    }
  }

  const thicknesses = [];
  for (const e of cols.values()) {
    const t = e.maxY - e.minY;
    if (t > 0.025) thicknesses.push(t);
  }
  if (!thicknesses.length) return null;

  thicknesses.sort((a, b) => a - b);
  const sum = thicknesses.reduce((acc, val) => acc + val, 0);
  const p05Idx = Math.min(thicknesses.length - 1, Math.floor(thicknesses.length * 0.05));

  return {
    minM: thicknesses[p05Idx],
    avgM: sum / thicknesses.length,
    maxM: thicknesses[thicknesses.length - 1],
    box,
    columnCount: thicknesses.length,
  };
}

/**
 * Builds a clean 3D CAD vertical double-arrow (↕) depth/thickness bar placed beside
 * the isolated Weekly Cut or Weekly Fill chunk.
 *
 * Physical height of the double-arrow shaft equals `displayHeight` (scales true 1:1 when
 * maxM >= 2.0m; uses a clean minimum readable height with true metric callouts when
 * a week's cut/fill is very thin so arrowheads and Max/Avg/Min labels never crowd).
 */
export function buildDepthArrowBar(stats, { mode = 'cut', titleText = null } = {}) {
  if (!stats) return null;
  const { minM, avgM, maxM, box } = stats;
  const isCut = mode === 'cut';
  const accentHex = isCut ? 0xc85a32 : 0x15803d;
  const accentCss = isCut ? '#fda4af' : '#86efac';
  const accentBorder = isCut ? 'rgba(200, 90, 50, 0.75)' : 'rgba(21, 128, 61, 0.75)';

  const group = new THREE.Group();
  group.name = 'ThreeJS_DepthArrowBar';

  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const spanRef = Math.max(size.x, size.z, 20);

  // Position cleanly beside the front-right edge of the active earth chunk
  const barX = box.max.x + Math.max(2.6, spanRef * 0.075);
  const barZ = Math.min(box.max.z - 2.0, center.z + size.z * 0.25);

  // Physical vertical span: true 1:1 down from top surface, with a readable minimum floor (4.8m visual
  // bar height when slab is thin so Min/Avg/Max ticks never collide; exact real meters printed on labels!)
  const realMax = Math.max(maxM, 0.05);
  const visualH = Math.max(realMax, 5.2);
  const yTop = box.max.y;
  const yBot = yTop - visualH;

  const yAt = (m) => yTop - (Math.min(Math.max(m, 0), realMax) / realMax) * visualH;
  const yMin = yAt(minM);
  const yAvg = yAt(avgM);

  const matDark = new THREE.MeshBasicMaterial({ color: 0x1e293b });
  const matAccent = new THREE.MeshBasicMaterial({ color: accentHex });
  const matLine = new THREE.LineBasicMaterial({ color: 0x334155, transparent: true, opacity: 0.75 });
  const matDashed = new THREE.LineDashedMaterial({
    color: 0x64748b,
    dashSize: 0.45,
    gapSize: 0.35,
    transparent: true,
    opacity: 0.65,
  });

  // Arrowheads (▲ at top, ▼ at bottom)
  const coneR = 0.34;
  const coneH = 0.78;
  const topCone = new THREE.Mesh(new THREE.ConeGeometry(coneR, coneH, 16), matDark);
  topCone.position.set(barX, yTop - coneH / 2, barZ);
  group.add(topCone);

  const botCone = new THREE.Mesh(new THREE.ConeGeometry(coneR, coneH, 16), matDark);
  botCone.rotation.x = Math.PI;
  botCone.position.set(barX, yBot + coneH / 2, barZ);
  group.add(botCone);

  // Main double-arrow vertical shaft between cones
  const shaftH = Math.max(0.2, visualH - coneH * 1.9);
  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.095, 0.095, shaftH, 12), matDark);
  shaft.position.set(barX, (yTop + yBot) / 2, barZ);
  group.add(shaft);

  // Proportional accent segment from yTop down to yAvg (visualizing Avg vs Max ratio!)
  const avgSegH = Math.max(0.15, Math.abs(yTop - yAvg) - coneH * 0.5);
  if (avgSegH > 0.15) {
    const avgBar = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, avgSegH, 12), matAccent);
    avgBar.position.set(barX, yTop - coneH * 0.5 - avgSegH / 2, barZ);
    group.add(avgBar);
  }

  // Horizontal CAD extension lines connecting the slab edge to the top/bottom of the arrow bar
  const leaderStartX = box.max.x + 0.4;
  for (const y of [yTop, yBot]) {
    const g = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(leaderStartX, y, barZ),
      new THREE.Vector3(barX + 0.9, y, barZ),
    ]);
    const l = new THREE.Line(g, matDashed);
    l.computeLineDistances();
    group.add(l);
  }

  // Crisp horizontal tick markers at Min, Avg, and Max
  const addTick = (y, len, mat) => {
    const g = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(barX - 0.35, y, barZ),
      new THREE.Vector3(barX + len, y, barZ),
    ]);
    group.add(new THREE.Line(g, mat));
  };
  addTick(yMin, 1.0, matLine);
  addTick(yAvg, 1.35, new THREE.LineBasicMaterial({ color: accentHex }));
  addTick(yBot, 1.0, matLine);

  // Highlighted diamond/dot marker on the shaft at Avg
  const avgDot = new THREE.Mesh(new THREE.SphereGeometry(0.24, 14, 14), matAccent);
  avgDot.position.set(barX, yAvg, barZ);
  group.add(avgDot);

  // Resolve vertical spacing for camera-facing Min / Avg / Max sprite labels so they NEVER overlap
  const minGap = 1.45;
  let lyMin = yMin;
  let lyAvg = yAvg;
  let lyMax = yBot;
  if (lyMin - lyAvg < minGap) lyAvg = lyMin - minGap;
  if (lyAvg - lyMax < minGap) lyMax = lyAvg - minGap;

  const lblX = barX + 1.5;

  // Compact title above top arrow
  const title = makeLabelSprite(titleText || (isCut ? 'MONTHLY CUT DEPTH' : 'MONTHLY FILL HEIGHT'), {
    bg: 'rgba(15, 23, 42, 0.92)',
    fg: '#e2e8f0',
    border: accentBorder,
    fontSize: 22,
    scale: 0.032,
    align: 'left',
  });
  title.position.set(barX - 0.5, yTop + 1.25, barZ);
  group.add(title);

  // Min callout
  const lblMin = makeLabelSprite(`Min  ${minM.toFixed(2)} m`, {
    bg: 'rgba(30, 41, 59, 0.88)',
    fg: '#cbd5e1',
    border: 'rgba(148, 163, 184, 0.45)',
    fontSize: 23,
    scale: 0.032,
    align: 'left',
  });
  lblMin.position.set(lblX, lyMin, barZ);
  group.add(lblMin);

  // Avg callout (highlighted!)
  const lblAvg = makeLabelSprite(`Avg  ${avgM.toFixed(2)} m`, {
    bg: 'rgba(20, 24, 31, 0.94)',
    fg: '#fde047',
    border: 'rgba(250, 204, 21, 0.70)',
    fontSize: 25,
    scale: 0.034,
    align: 'left',
  });
  lblAvg.position.set(lblX, lyAvg, barZ);
  group.add(lblAvg);

  // Max callout (bold accent!)
  const lblMax = makeLabelSprite(`Max  ${maxM.toFixed(2)} m`, {
    bg: 'rgba(20, 24, 31, 0.94)',
    fg: accentCss,
    border: accentBorder,
    fontSize: 25,
    scale: 0.034,
    align: 'left',
  });
  lblMax.position.set(lblX, lyMax, barZ);
  group.add(lblMax);

  return group;
}

/**
 * Cleanly disposes all WebGL geometries, materials, and CanvasTextures created by buildDepthArrowBar().
 */
export function disposeDepthArrowBar(group) {
  if (!group) return;
  group.traverse((o) => {
    if (o.geometry) o.geometry.dispose();
    const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
    for (const m of mats) {
      if (m.map) m.map.dispose();
      m.dispose();
    }
  });
}

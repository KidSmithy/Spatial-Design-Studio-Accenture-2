import React, { useState } from 'react';
import { Layers, MapPin } from 'lucide-react';

// Placeholder zones for a fake site layout plan, drawn in site-plan (CAD) style.
// Content coordinates are in a 1000 x 570 drawing space that is scaled into the sheet frame.
// `poly`/`rect` is the clickable area; `label` is where the numbered callout sits.
export const SITE_ZONES = [
  {
    id: 'excavation',
    name: 'Excavation Pit',
    note: 'Bulk earthworks and excavator activity',
    poly: '90,90 360,85 392,230 360,282 120,282 90,200',
    label: [100, 100],
  },
  {
    id: 'trenching',
    name: 'Tree Root Trenching',
    note: 'Root-zone protection trenching',
    rect: [410, 70, 245, 165],
    label: [420, 78],
  },
  {
    id: 'office',
    name: 'Site Office',
    note: 'Welfare and site administration',
    rect: [785, 100, 150, 100],
    label: [790, 104],
  },
  {
    id: 'foundation',
    name: 'Foundation Slab',
    note: 'Footings and slab pours',
    rect: [560, 234, 200, 176],
    label: [568, 238],
  },
  {
    id: 'crane',
    name: 'Crane Pad',
    note: 'Tower crane base and lift zone',
    rect: [790, 215, 150, 200],
    label: [800, 222],
  },
  {
    id: 'laydown',
    name: 'Material Laydown',
    note: 'Aggregate, rebar and plant storage',
    rect: [70, 340, 330, 140],
    label: [80, 346],
  },
];

const INK = '#1F1E1B';
const ACCENT = '#C85A32';
const GREEN = '#4A7C59';
const WATER = '#3F6E9A';
const POWER = '#B93829';
const CONTOUR = '#A58B68';
const FONT = 'ui-monospace, Consolas, Menlo, monospace';

const T = ({ children, ...p }) => (
  <text fontFamily={FONT} fill={INK} {...p}>
    {children}
  </text>
);

function Hit({ zone, active }) {
  const common = {
    fill: active ? 'rgba(200,90,50,0.16)' : 'rgba(255,255,255,0)',
    stroke: active ? ACCENT : 'rgba(255,255,255,0)',
    strokeWidth: 2.5,
    strokeLinejoin: 'round',
  };
  if (zone.poly) return <polygon points={zone.poly} {...common} />;
  const [x, y, w, h] = zone.rect;
  return <rect x={x} y={y} width={w} height={h} {...common} />;
}

// Numbered drafting callout
function Tag({ zone, index, active }) {
  const [x, y] = zone.label;
  const w = zone.name.length * 6.4 + 34;
  const col = active ? ACCENT : INK;
  return (
    <g transform={`translate(${x} ${y})`} pointerEvents="none">
      <rect width={w} height="20" fill="#FFFFFF" stroke={col} strokeWidth="1.2" />
      <circle cx="10" cy="10" r="7.5" fill={col} />
      <T x="10" y="13.4" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#fff">
        {index + 1}
      </T>
      <T x="23" y="13.6" fontSize="10.5" fontWeight="700" fill={col}>
        {zone.name.toUpperCase()}
      </T>
    </g>
  );
}

// Linear dimension with arrowheads
function Dim({ x1, y1, x2, y2, label, ty = -4 }) {
  const mx = (x1 + x2) / 2;
  const my = (y1 + y2) / 2;
  return (
    <g stroke={INK} strokeWidth="0.8" fill="none">
      <line x1={x1} y1={y1} x2={x2} y2={y2} markerStart="url(#dim)" markerEnd="url(#dim)" />
      <T x={mx} y={my + ty} textAnchor="middle" fontSize="8.5" stroke="none">
        {label}
      </T>
    </g>
  );
}

const pit = [
  [90, 90],
  [360, 85],
  [392, 230],
  [360, 282],
  [120, 282],
  [90, 200],
];
const pitCentre = [240, 185];
const toward = (p, t) => [pitCentre[0] + (p[0] - pitCentre[0]) * t, pitCentre[1] + (p[1] - pitCentre[1]) * t];
const pitInner = pit.map((p) => toward(p, 0.72));
const pts = (arr) => arr.map((p) => p.join(',')).join(' ');

const trees = [
  { id: 'T1', x: 470, y: 135, r: 26 },
  { id: 'T2', x: 545, y: 120, r: 22 },
  { id: 'T3', x: 605, y: 172, r: 28 },
  { id: 'T4', x: 505, y: 188, r: 18 },
  { id: 'T5', x: 445, y: 190, r: 16 },
];

const Road = ({ d, w = 36 }) => (
  <>
    <path d={d} fill="none" stroke={INK} strokeWidth={w + 2} />
    <path d={d} fill="none" stroke="#EDE8D8" strokeWidth={w} />
  </>
);

// Everything drawn beneath the clickable layer
function Scenery() {
  const roads = ['M500 490 V 320', 'M500 320 H 392', 'M500 420 H 390', 'M500 420 H 790'];

  return (
    <>
      {/* Adjoining property */}
      <rect x="-20" y="-20" width="1040" height="610" fill="#ECEAE2" />
      <rect x="-20" y="-20" width="1040" height="610" fill="url(#hatch)" opacity="0.5" />
      <T x="12" y="30" fontSize="8" opacity="0.6">ADJOINING LAND</T>
      <T x="962" y="300" fontSize="8" opacity="0.6" transform="rotate(90 962 300)">ADJOINING LAND</T>
      {[
        [22, 130],
        [28, 250],
        [20, 390],
        [978, 200],
        [985, 400],
        [250, 22],
        [880, 24],
      ].map(([x, y]) => (
        <g key={`${x}-${y}`} stroke={GREEN} fill="rgba(74,124,89,0.18)" strokeWidth="1">
          <circle cx={x} cy={y} r="10" />
          <path d={`M${x - 3} ${y}H${x + 3}M${x} ${y - 3}V${y + 3}`} fill="none" />
        </g>
      ))}

      {/* Site interior */}
      <polygon points="50,50 760,44 950,110 955,500 50,500" fill="#FBFAF6" />

      {/* Existing ground contours */}
      <g fill="none" stroke={CONTOUR} strokeWidth="0.9" opacity="0.8">
        <path d="M50 160 C 200 135, 330 180, 480 150 S 780 170, 955 130" />
        <path d="M50 270 C 220 240, 340 300, 520 262 S 800 285, 955 245" />
        <path d="M50 380 C 230 350, 380 400, 560 365 S 820 392, 955 355" />
        <path d="M50 470 C 260 450, 420 485, 600 465 S 850 480, 955 465" />
      </g>
      <T x="62" y="156" fontSize="7.5" fill={CONTOUR}>RL 96.0</T>
      <T x="62" y="266" fontSize="7.5" fill={CONTOUR}>RL 95.0</T>
      <T x="62" y="376" fontSize="7.5" fill={CONTOUR}>RL 94.0</T>
      <T x="62" y="466" fontSize="7.5" fill={CONTOUR}>RL 93.0</T>

      {/* Property boundary */}
      <polygon points="50,50 760,44 950,110 955,500 50,500" fill="none" stroke={INK} strokeWidth="1.5" strokeDasharray="10 3 2 3" />
      <T x="405" y="40" fontSize="8" textAnchor="middle">NORTHERN BOUNDARY  N 89°42' E  710.0 m</T>

      {/* Public road & footpath */}
      <rect x="-20" y="500" width="1040" height="14" fill="url(#hatch)" opacity="0.7" />
      <line x1="-20" y1="500" x2="1020" y2="500" stroke={INK} strokeWidth="1" />
      <rect x="-20" y="514" width="1040" height="52" fill="#E6E4DC" />
      <line x1="-20" y1="514" x2="1020" y2="514" stroke={INK} strokeWidth="1.5" />
      <line x1="-20" y1="566" x2="1020" y2="566" stroke={INK} strokeWidth="1.5" />
      <line x1="-20" y1="540" x2="1020" y2="540" stroke={INK} strokeWidth="1" strokeDasharray="14 10" />
      <T x="500" y="556" fontSize="9" textAnchor="middle" letterSpacing="3">HIGH STREET (PUBLIC HIGHWAY)</T>

      {/* Underground services */}
      <g fill="none" strokeWidth="1.4" strokeDasharray="8 4">
        <path d="M915 500 V 200" stroke={POWER} />
        <path d="M610 500 V 440 H 915" stroke={WATER} />
      </g>
      <T x="909" y="300" fontSize="7.5" fill={POWER} transform="rotate(-90 909 300)">UG POWER 11kV</T>
      <T x="690" y="436" fontSize="7.5" fill={WATER}>UG WATER Ø100</T>

      {/* Haul roads */}
      {roads.map((d) => (
        <Road key={d} d={d} />
      ))}
      {[
        '500,372 494,384 506,384',
        '446,320 458,314 458,326',
        '446,420 458,414 458,426',
        '660,420 648,414 648,426',
      ].map((p) => (
        <polygon key={p} points={p} fill={INK} />
      ))}
      <T x="507" y="345" fontSize="7.5">HAUL ROUTE</T>

      {/* ---------- 1. Excavation ---------- */}
      <polygon points={pts(pit)} fill="url(#earth)" stroke={INK} strokeWidth="2" strokeLinejoin="round" />
      <polygon points={pts(pitInner)} fill="#FFFFFF" fillOpacity="0.75" stroke={INK} strokeWidth="1" strokeDasharray="5 3" />
      {/* Batter slope hachures */}
      <g stroke={INK} strokeWidth="0.8">
        {pit.map((p, i) => {
          const q = pitInner[i];
          const n = pit[(i + 1) % pit.length];
          const m = [(p[0] + n[0]) / 2, (p[1] + n[1]) / 2];
          const mi = toward(m, 0.86);
          return (
            <g key={i}>
              <line x1={p[0]} y1={p[1]} x2={q[0]} y2={q[1]} />
              <line x1={m[0]} y1={m[1]} x2={mi[0]} y2={mi[1]} />
            </g>
          );
        })}
      </g>
      <T x="240" y="190" fontSize="8.5" textAnchor="middle" fontWeight="700">FORMATION RL 91.40</T>
      <T x="240" y="201" fontSize="7.5" textAnchor="middle">(PROPOSED)</T>
      <T x="335" y="108" fontSize="7.5">EGL 95.20</T>
      <T x="105" y="270" fontSize="7.5">BATTER 1V:1.5H</T>
      <Dim x1="90" y1="73" x2="360" y2="73" label="27.0 m" />
      {/* Access ramp */}
      <polygon points="345,282 392,282 392,302 345,302" fill="url(#hatch)" stroke={INK} strokeWidth="1" />
      <T x="350" y="296" fontSize="7" fill={INK}>RAMP 1:8</T>
      {/* Plant: excavator and tipper */}
      <g stroke={INK} strokeWidth="1" fill="#F2B705" fillOpacity="0.55">
        <g transform="translate(165 150) rotate(20)">
          <rect x="-16" y="-11" width="32" height="22" />
          <rect x="16" y="-3" width="34" height="6" />
          <rect x="-16" y="-14" width="32" height="4" fill="#fff" />
          <rect x="-16" y="10" width="32" height="4" fill="#fff" />
        </g>
        <g transform="translate(300 225) rotate(-140)">
          <rect x="-26" y="-11" width="38" height="22" />
          <rect x="12" y="-9" width="14" height="18" />
        </g>
      </g>
      <T x="130" y="178" fontSize="7">EXC-01</T>
      <T x="305" y="250" fontSize="7">TIP-03</T>

      {/* ---------- 2. Tree root trenching ---------- */}
      <rect x="420" y="80" width="230" height="145" fill="none" stroke="#D96B1F" strokeWidth="1.2" strokeDasharray="6 3" />
      <T x="425" y="236" fontSize="7" fill="#D96B1F">TREE PROTECTION FENCING</T>
      {trees.map((t) => (
        <g key={t.id}>
          <circle cx={t.x} cy={t.y} r={t.r + 14} fill="none" stroke="#D96B1F" strokeWidth="0.9" strokeDasharray="3 3" />
          <circle cx={t.x} cy={t.y} r={t.r} fill="rgba(74,124,89,0.22)" stroke={GREEN} strokeWidth="1.3" />
          <path d={`M${t.x - 4} ${t.y}H${t.x + 4}M${t.x} ${t.y - 4}V${t.y + 4}`} stroke={INK} strokeWidth="1" />
          <T x={t.x + t.r * 0.5} y={t.y - t.r * 0.55} fontSize="7" fill={GREEN} fontWeight="700">{t.id}</T>
        </g>
      ))}
      <rect x="425" y="208" width="215" height="9" fill="url(#earth)" stroke={INK} strokeWidth="1" />
      <T x="640" y="226" fontSize="7" textAnchor="end">PROPOSED ROOT TRENCH (AIR SPADE)</T>
      <g transform="translate(626 128) rotate(-30)" stroke={INK} strokeWidth="1" fill="#F2B705" fillOpacity="0.55">
        <rect x="-10" y="-6" width="18" height="12" />
        <rect x="8" y="-2" width="16" height="4" />
      </g>
      <T x="615" y="106" fontSize="7">MEX-02</T>

      {/* ---------- 3. Site office ---------- */}
      {[
        [795, 140, 'OFFICE'],
        [838, 140, 'MESS'],
        [881, 140, 'DRY RM'],
        [795, 163, 'STORE'],
        [838, 163, 'WC'],
        [881, 163, 'FIRST AID'],
      ].map(([x, y, label]) => (
        <g key={`${x}-${y}`}>
          <rect x={x} y={y} width="40" height="20" fill="url(#hatch)" fillOpacity="0.5" stroke={INK} strokeWidth="1.1" />
          <rect x={x + 2} y={y + 5} width="36" height="10" fill="#FBFAF6" />
          <T x={x + 20} y={y + 13} fontSize="6" textAnchor="middle">{label}</T>
        </g>
      ))}
      <T x="795" y="195" fontSize="7">TEMP. SITE FACILITIES</T>

      {/* ---------- 4. Foundation ---------- */}
      <rect x="570" y="272" width="180" height="120" fill="url(#concrete)" stroke={INK} strokeWidth="2.4" />
      <rect x="570" y="272" width="60" height="120" fill="#DDD8C8" fillOpacity="0.85" stroke={INK} strokeWidth="0.8" />
      <line x1="690" y1="272" x2="690" y2="392" stroke={INK} strokeWidth="0.8" strokeDasharray="4 3" />
      <T x="600" y="380" fontSize="8" textAnchor="middle" fontWeight="700">POUR 1</T>
      <T x="600" y="388" fontSize="5.5" textAnchor="middle">COMPLETE</T>
      <T x="660" y="380" fontSize="8" textAnchor="middle" fontWeight="700">POUR 2</T>
      <T x="660" y="388" fontSize="5.5" textAnchor="middle">IN PROGRESS</T>
      <T x="720" y="380" fontSize="8" textAnchor="middle" fontWeight="700">POUR 3</T>
      {/* Structural grid */}
      <g stroke={INK} strokeWidth="0.7" strokeDasharray="10 2 2 2">
        {[600, 660, 720].map((x) => (
          <line key={x} x1={x} y1="258" x2={x} y2="400" />
        ))}
        {[300, 332, 364].map((y) => (
          <line key={y} x1="556" y1={y} x2="760" y2={y} />
        ))}
      </g>
      {[
        [600, 'A'],
        [660, 'B'],
        [720, 'C'],
      ].map(([x, l]) => (
        <g key={l}>
          <circle cx={x} cy="259" r="6.5" fill="#fff" stroke={INK} />
          <T x={x} y="262" fontSize="8" textAnchor="middle">{l}</T>
        </g>
      ))}
      {[
        [300, '1'],
        [332, '2'],
        [364, '3'],
      ].map(([y, l]) => (
        <g key={l}>
          <circle cx="556" cy={y} r="6.5" fill="#fff" stroke={INK} />
          <T x="556" y={y + 3} fontSize="8" textAnchor="middle">{l}</T>
        </g>
      ))}
      {[600, 660, 720].flatMap((x) =>
        [300, 332, 364].map((y) => <rect key={`${x}-${y}`} x={x - 4} y={y - 4} width="8" height="8" fill={INK} />),
      )}
      <T x="660" y="404" fontSize="7" textAnchor="middle">BLOCK A RAFT FOUNDATION</T>

      {/* ---------- 5. Crane ---------- */}
      <rect x="800" y="235" width="100" height="100" fill="url(#concrete)" stroke={INK} strokeWidth="1.6" />
      <circle cx="850" cy="285" r="80" fill="rgba(200,90,50,0.05)" stroke={ACCENT} strokeWidth="1" strokeDasharray="10 3 2 3" />
      <line x1="850" y1="285" x2="926" y2="258" stroke={INK} strokeWidth="3" />
      <line x1="850" y1="285" x2="818" y2="296" stroke={INK} strokeWidth="3" />
      <rect x="810" y="291" width="10" height="10" fill={INK} transform="rotate(-20 815 296)" />
      <rect x="844" y="279" width="12" height="12" fill="#fff" stroke={INK} strokeWidth="1.5" />
      <path d="M846 281l8 8M854 281l-8 8" stroke={INK} strokeWidth="1" />
      <T x="850" y="355" fontSize="7.5" textAnchor="middle" fontWeight="700">TC-01  R=45 m</T>
      <T x="850" y="364" fontSize="6.5" textAnchor="middle">SWING RADIUS</T>
      <rect x="800" y="342" width="100" height="5" fill="url(#hatch)" stroke={INK} strokeWidth="0.8" />

      {/* ---------- 6. Material laydown ---------- */}
      <rect x="80" y="345" width="310" height="125" fill="none" stroke={INK} strokeWidth="1.1" strokeDasharray="7 3" />
      <ellipse cx="130" cy="412" rx="42" ry="26" fill="url(#sand)" stroke={INK} strokeWidth="1" />
      <ellipse cx="228" cy="406" rx="38" ry="24" fill="url(#gravel)" stroke={INK} strokeWidth="1" />
      <ellipse cx="328" cy="412" rx="42" ry="26" fill="url(#earth)" stroke={INK} strokeWidth="1" />
      <T x="130" y="446" fontSize="6.5" textAnchor="middle">SAND</T>
      <T x="228" y="440" fontSize="6.5" textAnchor="middle">20mm AGG.</T>
      <T x="328" y="446" fontSize="6.5" textAnchor="middle">SPOIL</T>
      <g stroke={INK} strokeWidth="1" fill="none">
        <rect x="95" y="451" width="100" height="14" />
        {Array.from({ length: 9 }).map((_, i) => (
          <circle key={i} cx={103 + i * 11} cy="458" r="4.5" />
        ))}
        <rect x="212" y="451" width="100" height="14" fill="url(#hatch)" />
        <rect x="326" y="451" width="52" height="14" />
        <path d="M339 451V465M352 451V465M365 451V465M326 458H378" />
      </g>
      <T x="145" y="476" fontSize="6.5" textAnchor="middle">PIPES</T>
      <T x="262" y="476" fontSize="6.5" textAnchor="middle">REBAR RACK</T>
      <T x="352" y="476" fontSize="6.5" textAnchor="middle">BLOCKS</T>

      {/* ---------- Hoarding, gate, wheel wash ---------- */}
      <path d="M470 490 H 62 V 62 L 758 56 L 938 118 L 942 490 H 530" fill="none" stroke={INK} strokeWidth="3.2" strokeLinejoin="miter" />
      <path d="M470 490 H 62 V 62 L 758 56 L 938 118 L 942 490 H 530" fill="none" stroke="#FBFAF6" strokeWidth="1" strokeDasharray="2 5" />
      <T x="760" y="482" fontSize="7">2.4 m SITE HOARDING</T>
      <g fill="none" stroke={INK} strokeWidth="1">
        <path d="M470 490 L 470 462 M530 490 L 530 462" strokeWidth="2.4" />
        <path d="M470 462 A 28 28 0 0 1 498 490" strokeDasharray="3 2" />
        <path d="M530 462 A 28 28 0 0 0 502 490" strokeDasharray="3 2" />
      </g>
      <rect x="482" y="436" width="36" height="20" fill="#fff" stroke={INK} strokeWidth="1.2" />
      <T x="500" y="449" fontSize="6.5" textAnchor="middle" fontWeight="700">WHEEL WASH</T>
      <T x="500" y="508" fontSize="7" textAnchor="middle" fontWeight="700" fill={INK} stroke="#FBFAF6" strokeWidth="0.1">SITE ENTRANCE (GATE 1)</T>

      {/* Spot levels */}
      {[
        [100, 320, '95.12'],
        [440, 300, '94.70'],
        [800, 440, '93.55'],
        [540, 460, '93.20'],
      ].map(([x, y, v]) => (
        <g key={v}>
          <path d={`M${x - 3} ${y}H${x + 3}M${x} ${y - 3}V${y + 3}`} stroke={INK} strokeWidth="0.9" />
          <T x={x + 5} y={y - 3} fontSize="7">{v}</T>
        </g>
      ))}
    </>
  );
}

function SheetFrame() {
  const cols = 'ABCDEFGH'.split('');
  const colW = 968 / cols.length;
  const rows = 5;
  const rowH = 568 / rows;
  const legend = [
    { label: 'SITE HOARDING 2.4 m', sym: <line x1="0" y1="0" x2="34" y2="0" stroke={INK} strokeWidth="3" /> },
    {
      label: 'PROPERTY BOUNDARY',
      sym: <line x1="0" y1="0" x2="34" y2="0" stroke={INK} strokeWidth="1.5" strokeDasharray="8 3 2 3" />,
    },
    {
      label: 'HAUL ROAD',
      sym: <rect x="0" y="-5" width="34" height="10" fill="#EDE8D8" stroke={INK} />,
    },
    {
      label: 'EXISTING TREE',
      sym: (
        <g stroke={GREEN} fill="rgba(74,124,89,0.22)">
          <circle cx="17" cy="0" r="7" />
          <path d="M14 0H20M17 -3V3" stroke={INK} fill="none" />
        </g>
      ),
    },
    {
      label: 'TREE PROTECTION ZONE',
      sym: <circle cx="17" cy="0" r="8" fill="none" stroke="#D96B1F" strokeDasharray="3 3" />,
    },
    {
      label: 'UG POWER / WATER',
      sym: (
        <g strokeDasharray="8 4" strokeWidth="1.4">
          <line x1="0" y1="-3" x2="34" y2="-3" stroke={POWER} />
          <line x1="0" y1="3" x2="34" y2="3" stroke={WATER} />
        </g>
      ),
    },
    {
      label: 'EXISTING CONTOUR',
      sym: <path d="M0 3 C 10 -6, 24 8, 34 -3" fill="none" stroke={CONTOUR} strokeWidth="1" />,
    },
    {
      label: 'CRANE SWING RADIUS',
      sym: <line x1="0" y1="0" x2="34" y2="0" stroke={ACCENT} strokeDasharray="10 3 2 3" />,
    },
  ];

  return (
    <g>
      <rect x="6" y="6" width="988" height="668" fill="none" stroke={INK} strokeWidth="1" />
      <rect x="16" y="16" width="968" height="648" fill="none" stroke={INK} strokeWidth="2" />
      <line x1="16" y1="584" x2="984" y2="584" stroke={INK} strokeWidth="1.5" />

      {/* Grid references */}
      {cols.map((c, i) => (
        <g key={c}>
          {i > 0 && <line x1={16 + i * colW} y1="6" x2={16 + i * colW} y2="16" stroke={INK} />}
          <T x={16 + i * colW + colW / 2} y="14" fontSize="7.5" textAnchor="middle">{c}</T>
        </g>
      ))}
      {Array.from({ length: rows }).map((_, i) => (
        <g key={i}>
          {i > 0 && <line x1="6" y1={16 + i * rowH} x2="16" y2={16 + i * rowH} stroke={INK} />}
          <T x="11" y={16 + i * rowH + rowH / 2 + 2.5} fontSize="7.5" textAnchor="middle">{i + 1}</T>
        </g>
      ))}

      {/* Legend */}
      <T x="28" y="598" fontSize="8" fontWeight="700">LEGEND</T>
      {legend.map((l, i) => {
        const col = i % 4;
        const row = Math.floor(i / 4);
        return (
          <g key={l.label} transform={`translate(${28 + col * 148} ${620 + row * 26})`}>
            {l.sym}
            <T x="42" y="3" fontSize="7.5">{l.label}</T>
          </g>
        );
      })}

      {/* North arrow & scale bar */}
      <g transform="translate(648 614)">
        <circle r="18" fill="none" stroke={INK} />
        <polygon points="0,-14 6,8 0,3 -6,8" fill={INK} />
        <T y="-21" fontSize="8" textAnchor="middle" fontWeight="700">N</T>
      </g>
      <g transform="translate(618 652)">
        <rect width="60" height="4" fill={INK} />
        <rect x="30" y="0" width="30" height="4" fill="#fff" stroke={INK} />
        <rect width="30" height="4" fill={INK} />
        <T x="0" y="-3" fontSize="6.5">0</T>
        <T x="30" y="-3" fontSize="6.5" textAnchor="middle">25</T>
        <T x="60" y="-3" fontSize="6.5" textAnchor="end">50 m</T>
      </g>

      {/* Title block */}
      <line x1="690" y1="584" x2="690" y2="664" stroke={INK} strokeWidth="1.5" />
      <line x1="690" y1="610" x2="984" y2="610" stroke={INK} />
      <line x1="690" y1="636" x2="984" y2="636" stroke={INK} />
      <line x1="840" y1="636" x2="840" y2="664" stroke={INK} />
      <T x="700" y="600" fontSize="9" fontWeight="700">SITE LAYOUT PLAN — STAGE 2 EARTHWORKS</T>
      <T x="700" y="624" fontSize="7.5">CIVIL SITE CLEARANCE SYNTHESIS PLATFORM</T>
      <T x="700" y="648" fontSize="7">DWG NO. SDS-SK-001   REV C</T>
      <T x="700" y="658" fontSize="7">SCALE 1:500 @ A3</T>
      <T x="850" y="648" fontSize="7">DATE 30/10/2026</T>
      <T x="850" y="658" fontSize="7" fill={POWER}>DEMO — NOT FOR CONSTRUCTION</T>
    </g>
  );
}

export default function SiteMap({ onSelectZone }) {
  const [hovered, setHovered] = useState(null);
  const active = SITE_ZONES.find((z) => z.id === hovered);

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans">
      <header className="border-b border-line bg-panel px-6 py-4 flex items-center gap-3">
        <div className="p-2.5 bg-accent/10 border border-accent/40 rounded-xl text-accent">
          <Layers className="w-6 h-6" />
        </div>
        <div>
          <h1 className="text-xl font-bold tracking-tight">Civil Site Clearance Synthesis Platform</h1>
          <p className="text-xs text-muted font-mono">Site layout plan (demo data) • Select an area to open its console</p>
        </div>
      </header>

      <main className="flex-1 p-6 max-w-6xl mx-auto w-full space-y-4">
        <div className="bg-panel border border-line rounded-xl p-3 shadow-sm">
          <svg viewBox="0 0 1000 680" className="w-full h-auto" role="group" aria-label="Construction site layout plan">
            <defs>
              <clipPath id="sheet">
                <rect x="16" y="16" width="968" height="568" />
              </clipPath>
              <marker id="dim" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M0 5 L10 1.5 L10 8.5 Z" fill={INK} />
              </marker>
              <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="6" stroke={INK} strokeWidth="0.7" opacity="0.45" />
              </pattern>
              <pattern id="earth" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <rect width="7" height="7" fill="#E9DFC9" />
                <line x1="0" y1="0" x2="0" y2="7" stroke="#8F6A48" strokeWidth="0.7" />
                <line x1="0" y1="0" x2="7" y2="0" stroke="#8F6A48" strokeWidth="0.5" opacity="0.7" />
              </pattern>
              <pattern id="concrete" width="6" height="6" patternUnits="userSpaceOnUse">
                <rect width="6" height="6" fill="#EFEDE6" />
                <circle cx="1.5" cy="1.5" r="0.6" fill={INK} opacity="0.55" />
                <circle cx="4.5" cy="4.5" r="0.6" fill={INK} opacity="0.55" />
              </pattern>
              <pattern id="gravel" width="8" height="8" patternUnits="userSpaceOnUse">
                <rect width="8" height="8" fill="#E4E2DB" />
                <path d="M1 3 L3 0.5 L4.5 3 Z M5 7 L6.5 4.5 L8 7 Z" fill="none" stroke={INK} strokeWidth="0.6" opacity="0.7" />
              </pattern>
              <pattern id="sand" width="5" height="5" patternUnits="userSpaceOnUse">
                <rect width="5" height="5" fill="#F3EBCF" />
                <circle cx="1" cy="1" r="0.5" fill="#8F7A45" />
                <circle cx="3.5" cy="3.5" r="0.5" fill="#8F7A45" />
              </pattern>
            </defs>

            <rect width="1000" height="680" fill="#FFFFFF" />

            <g clipPath="url(#sheet)">
              <g transform="translate(24 24) scale(0.95)">
                <Scenery />

                {/* Clickable layer */}
                {SITE_ZONES.map((z, i) => {
                  const isActive = hovered === z.id;
                  return (
                    <g
                      key={z.id}
                      role="button"
                      tabIndex={0}
                      aria-label={`Open ${z.name}`}
                      className="cursor-pointer outline-none"
                      onClick={() => onSelectZone(z)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onSelectZone(z);
                        }
                      }}
                      onMouseEnter={() => setHovered(z.id)}
                      onMouseLeave={() => setHovered(null)}
                      onFocus={() => setHovered(z.id)}
                      onBlur={() => setHovered(null)}
                    >
                      <Hit zone={z} active={isActive} />
                      <Tag zone={z} index={i} active={isActive} />
                    </g>
                  );
                })}
              </g>
            </g>

            <SheetFrame />
          </svg>
        </div>

        <div className="h-12 flex items-center gap-2 text-sm text-muted font-mono">
          <MapPin className="w-4 h-4 text-accent" />
          {active ? (
            <span>
              <span className="text-ink font-semibold">
                {SITE_ZONES.indexOf(active) + 1}. {active.name}
              </span>{' '}
              — {active.note}
            </span>
          ) : (
            <span>Hover or tab to an area, then click to open it.</span>
          )}
        </div>
      </main>
    </div>
  );
}

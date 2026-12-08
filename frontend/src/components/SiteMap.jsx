import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import logo from './logo.jpg';
import { SITE_ZONES } from '../constants/zones';
import PageToggle from './PageToggle';
import Hint from './Hint';
import HeaderClock from './HeaderClock';
import useSiteStatus from '../useSiteStatus';

export { SITE_ZONES };

const INK = '#1F1E1B';
const ACCENT = '#C85A32'; // drawing markings (exclusion zones, buffers)
const HOVER = '#5B4A9E'; // highlight for the zone or camera under the pointer
const GREEN = '#4A7C59';
const WATER = '#3F6E9A';
const POWER = '#B93829';

// Zone number colours on the map, matching the Site Overview (amber / purple / green)
const STATUS_COLOUR = { need: '#E39B2D', clearing: '#5B4A9E', verified: '#3F7A55' };
const STATUS_KEY = [
  { id: 'need', label: 'Needs an RTO' },
  { id: 'clearing', label: 'Clearing' },
  { id: 'verified', label: 'Verified' },
];

// Camera markers on the drawing. Each opens its site's Insights tab.
const CAMERA_STATIONS = [
  { label: 'CAM 01', x: 75, y: 350, angle: 35, site: 'civil', zone: 'cam1' },
  { label: 'CAM 02', x: 385, y: 470, angle: -65, site: 'civil', zone: 'cam2' },
  { label: 'CAM 03', x: 385, y: 285, angle: -125, site: 'spidle', zone: 'spidle_cam' },
  { label: 'CAM 04', x: 885, y: 200, angle: -105, site: 'cambridge', zone: 'cambridge_cam' },
  { label: 'CAM 05', x: 915, y: 460, angle: -135, site: 'huntington', zone: 'huntington_cam' },
];
const CONTOUR = '#A58B68';
const FONT = '"Plus Jakarta Sans", system-ui, sans-serif';

const T = ({ children, ...p }) => (
  <text fontFamily={FONT} fill={INK} {...p}>
    {children}
  </text>
);

function Hit({ zone, active }) {
  const common = {
    fill: active ? 'rgba(91,74,158,0.14)' : 'rgba(255,255,255,0)',
    stroke: active ? HOVER : 'rgba(255,255,255,0)',
    strokeWidth: 2.5,
    strokeLinejoin: 'round',
  };
  if (zone.poly) return <polygon points={zone.poly} {...common} />;
  const [x, y, w, h] = zone.rect;
  return <rect x={x} y={y} width={w} height={h} {...common} />;
}

// Numbered drafting callout with camera count badge
function Tag({ zone, index, active, status }) {
  const [x, y] = zone.label;
  const nameW = zone.name.length * 6.4 + 34;
  const camCount = zone.cameraCount || (zone.id === 'civil' ? 2 : 1);
  const camText = camCount === 1 ? '1 CAM' : `${camCount} CAMS`;
  const badgeW = 56;
  const statusText = STATUS_KEY.find((k) => k.id === status)?.label;
  const statusW = statusText ? statusText.length * 5.6 + 18 : 0;
  const col = active ? HOVER : INK;
  const camBg = active ? HOVER : '#EDE8D8';
  const camTextCol = active ? '#FFFFFF' : INK;

  return (
    <g transform={`translate(${x} ${y})`} pointerEvents="none">
      {/* Zone Title Box */}
      <rect width={nameW} height="20" fill="#FFFFFF" stroke={col} strokeWidth="1.2" />
      <circle cx="10" cy="10" r="7.5" fill={STATUS_COLOUR[status] || col} />
      <T x="10" y="13.4" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#fff">
        {index + 1}
      </T>
      <T x="23" y="13.6" fontSize="10.5" fontWeight="700" fill={col}>
        {zone.name.toUpperCase()}
      </T>

      {/* Camera Count Pill */}
      <g transform={`translate(${nameW + 4} 0)`}>
        <rect width={badgeW} height="20" fill={camBg} stroke={col} strokeWidth="1.2" />
        {/* Compact Camera SVG Glyph */}
        <path
          d="M 6 6 L 9.5 6 L 11 8 L 16 8 A 1.5 1.5 0 0 1 17.5 9.5 L 17.5 14.5 A 1.5 1.5 0 0 1 16 16 L 6 16 A 1.5 1.5 0 0 1 4.5 14.5 L 4.5 9.5 A 1.5 1.5 0 0 1 6 8 L 7.5 8 Z"
          fill="none"
          stroke={camTextCol}
          strokeWidth="0.9"
        />
        <circle cx="11" cy="12" r="2.2" fill="none" stroke={camTextCol} strokeWidth="0.8" />
        <T x="22" y="13.6" fontSize="8.5" fontWeight="700" fill={camTextCol}>
          {camText}
        </T>
      </g>

      {/* On hover: the zone's status, in its status colour */}
      {active && statusText && (
        <g transform={`translate(${nameW + badgeW + 8} 0)`}>
          <rect width={statusW} height="20" rx="10" fill={STATUS_COLOUR[status]} />
          <T x={statusW / 2} y="13.6" textAnchor="middle" fontSize="8.5" fontWeight="700" fill="#FFFFFF">
            {statusText.toUpperCase()}
          </T>
        </g>
      )}
    </g>
  );
}

// Fixed CCTV Camera station marker on the CAD drawing with field-of-view cone
function CameraStation({ x, y, angle = 0, label, active = false }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      {/* Field of view cone */}
      <g transform={`rotate(${angle})`}>
        <path
          d="M 0 0 L -22 42 A 46 46 0 0 0 22 42 Z"
          fill={active ? 'rgba(91,74,158,0.18)' : 'rgba(63,110,154,0.12)'}
          stroke={active ? HOVER : WATER}
          strokeWidth="0.8"
          strokeDasharray="3 2"
        />
      </g>
      {/* Camera mast & mount */}
      <circle cx="0" cy="0" r="5" fill="#FFFFFF" stroke={active ? HOVER : INK} strokeWidth="1.2" />
      <circle cx="0" cy="0" r="2.2" fill={active ? HOVER : WATER} />
      {/* Direction indicator */}
      <g transform={`rotate(${angle})`}>
        <polygon points="0,-6 2.5,-2.5 -2.5,-2.5" fill={active ? HOVER : INK} />
      </g>
      {/* Callout pill */}
      <rect x="-18" y="-16" width="36" height="10" fill="#FFFFFF" stroke={active ? HOVER : INK} strokeWidth="0.8" rx="1" />
      <T x="0" y="-8.5" fontSize="6" textAnchor="middle" fontWeight="700" fill={active ? HOVER : INK}>
        {label}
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

const RoadLayer = ({ paths, w = 36 }) => (
  <>
    {paths.map((d) => (
      <path key={`out-${d}`} d={d} fill="none" stroke={INK} strokeWidth={w + 2} strokeLinejoin="miter" />
    ))}
    {paths.map((d) => (
      <path key={`in-${d}`} d={d} fill="none" stroke="#EDE8D8" strokeWidth={w} strokeLinejoin="miter" />
    ))}
  </>
);

// Everything drawn beneath the clickable layer
function Scenery() {
  const roads = ['M500 490 V 320 H 392', 'M390 420 H 750 V 490'];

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
      <RoadLayer paths={roads} />
      {[
        '500,372 494,384 506,384',
        '446,320 458,314 458,326',
        '446,420 458,414 458,426',
        '650,420 638,414 638,426',
        '750,455 744,443 756,443',
      ].map((p) => (
        <polygon key={p} points={p} fill={INK} />
      ))}
      <T x="442" y="374" fontSize="7.5" textAnchor="middle">HAUL ROUTE</T>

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

      {/* ---------- 2. Cambridge Hall Demolition Site ---------- */}
      {/* Adjoining Campus Complex (North Protected Structure) */}
      <rect x="535" y="54" width="160" height="34" fill="#EAE6DA" stroke={INK} strokeWidth="1.2" />
      <path d="M535 54 L 695 88 M535 88 L 695 54" stroke={INK} strokeWidth="0.5" opacity="0.25" />
      <T x="615" y="69" fontSize="6.5" textAnchor="middle" fontWeight="700">ADJOINING ACADEMIC COMPLEX</T>
      <T x="615" y="79" fontSize="5" textAnchor="middle" fill="#666">(PROTECTED EXISTING STRUCTURE — MAINTAIN BUFFER)</T>
      <line x1="535" y1="91" x2="695" y2="91" stroke={ACCENT} strokeWidth="1.2" strokeDasharray="4 2" />
      <T x="615" y="97" fontSize="4.5" fill={ACCENT} textAnchor="middle">5.0m PROTECTION BUFFER & DUST CURTAIN</T>

      {/* Demolition Contractor Field Compound (Office / Welfare Cabins) */}
      {[
        [760, 114, 'DEMO HQ'],
        [802, 114, 'RTO CABIN'],
        [844, 114, 'SAFETY/FA'],
        [760, 135, 'MESS RM'],
        [802, 135, 'AIR SENSOR'],
        [844, 135, 'DECON/WC'],
      ].map(([x, y, label]) => (
        <g key={`${x}-${y}`}>
          <rect x={x} y={y} width="38" height="17" fill="url(#hatch)" fillOpacity="0.5" stroke={INK} strokeWidth="1" />
          <rect x={x + 2} y={y + 3.5} width="34" height="9" fill="#FBFAF6" />
          <T x={x + 19} y={y + 10.5} fontSize="5.5" textAnchor="middle" fontWeight="700">{label}</T>
        </g>
      ))}
      <T x="821" y="162" fontSize="6" textAnchor="middle">DEMOLITION CONTRACTOR FIELD STATION</T>

      {/* Demolition Staging & Sorting Yard (Asphalt / Crushed-rock pad) */}
      <polygon points="625,172 905,172 905,272 625,272" fill="#F7F5EE" stroke={INK} strokeWidth="1" strokeDasharray="5 3" />
      <T x="765" y="183" fontSize="6.5" textAnchor="middle" fontWeight="700" letterSpacing="1">DEMOLITION STAGING & RECYCLING YARD</T>

      {/* Cambridge Residence Hall Building Footprint (L-Shaped Masonry Dormitory) */}
      {/* Outer L-shaped Demolition footprint */}
      <polygon
        points="540,132 720,132 720,172 615,172 615,268 540,268"
        fill="url(#demohatch)"
        stroke={INK}
        strokeWidth="2.2"
        strokeLinejoin="round"
      />
      {/* Mansard roof green band / eaves detailing */}
      <polygon
        points="540,132 720,132 720,142 550,142 550,268 540,268"
        fill="rgba(74,124,89,0.22)"
        stroke={GREEN}
        strokeWidth="0.8"
      />
      <polygon
        points="710,132 720,132 720,172 710,172"
        fill="rgba(74,124,89,0.22)"
        stroke={GREEN}
        strokeWidth="0.8"
      />
      <polygon
        points="605,172 615,172 615,268 605,268"
        fill="rgba(74,124,89,0.22)"
        stroke={GREEN}
        strokeWidth="0.8"
      />
      {/* Roof hip & ridge drafting lines */}
      <line x1="540" y1="132" x2="568" y2="152" stroke={INK} strokeWidth="0.7" strokeDasharray="3 2" />
      <line x1="720" y1="132" x2="700" y2="152" stroke={INK} strokeWidth="0.7" strokeDasharray="3 2" />
      <line x1="568" y1="152" x2="700" y2="152" stroke={INK} strokeWidth="0.8" strokeDasharray="6 3" />
      <line x1="578" y1="152" x2="578" y2="252" stroke={INK} strokeWidth="0.8" strokeDasharray="6 3" />
      <line x1="540" y1="268" x2="578" y2="252" stroke={INK} strokeWidth="0.7" strokeDasharray="3 2" />
      <line x1="615" y1="268" x2="578" y2="252" stroke={INK} strokeWidth="0.7" strokeDasharray="3 2" />

      {/* Structural Dormitory Room Bays (Bays 1 - 4) */}
      {[162, 188, 214, 240].map((y, idx) => (
        <g key={y}>
          <line x1="540" y1={y} x2="615" y2={y} stroke={INK} strokeWidth="0.7" strokeDasharray="3 2" />
          <T x="546" y={y - 3} fontSize="4.8" fill="#666">BAY 0{idx + 1}</T>
        </g>
      ))}
      <line x1="668" y1="132" x2="668" y2="172" stroke={INK} strokeWidth="0.7" strokeDasharray="3 2" />
      <T x="668" y="148" fontSize="5" textAnchor="middle" fill="#666">NORTH WING</T>

      {/* Cambridge Hall text labels */}
      <rect x="546" y="190" width="63" height="38" fill="#FFFFFF" fillOpacity="0.88" stroke={INK} strokeWidth="0.8" />
      <T x="577.5" y="201" fontSize="7" textAnchor="middle" fontWeight="700">CAMBRIDGE HALL</T>
      <T x="577.5" y="210" fontSize="5.5" textAnchor="middle" fill="#B93829" fontWeight="700">4-STOREY RESIDENCE</T>
      <T x="577.5" y="218" fontSize="5" textAnchor="middle">(FULL DEMOLITION)</T>
      <T x="577.5" y="225" fontSize="4.6" textAnchor="middle" fill="#666">EGL 96.40, HT 16.5m</T>

      {/* Active Teardown Bite Face & Drop Zone */}
      <path
        d="M 615,205 C 609,213 608,224 611,234 C 608,243 611,252 615,259"
        stroke="#B93829"
        strokeWidth="2.2"
        strokeDasharray="4 2"
        fill="none"
      />
      {/* Exclusion drop radius arc */}
      <path
        d="M 615,192 A 44 44 0 0 1 615,268"
        fill="rgba(200,90,50,0.08)"
        stroke={ACCENT}
        strokeWidth="1.2"
        strokeDasharray="5 3"
      />
      <T x="650" y="253" fontSize="5.5" fill={ACCENT} fontWeight="700">EXCLUSION ZONE</T>
      <T x="650" y="261" fontSize="4.8" fill={ACCENT}>R=15m COLLAPSE RADIUS</T>

      {/* HRD-01: High-Reach Demolition Excavator (CAT 340 UHD, 28m Telescopic Boom) */}
      <g stroke={INK} strokeWidth="1">
        {/* Crawler treads */}
        <rect x="682" y="226" width="28" height="18" fill="#2C3E50" rx="3" />
        <line x1="682" y1="232" x2="710" y2="232" stroke="#F2B705" strokeWidth="2" />
        <line x1="682" y1="238" x2="710" y2="238" stroke="#F2B705" strokeWidth="2" />
        {/* Cab and rotating house */}
        <rect x="687" y="228" width="16" height="13" fill="#F2B705" />
        <rect x="685" y="230" width="6" height="7" fill="#AED6F1" stroke={INK} strokeWidth="0.8" />
        {/* 3-piece high-reach boom extending to bite face */}
        <line x1="693" y1="232" x2="653" y2="235" stroke="#F2B705" strokeWidth="3.6" />
        <line x1="653" y1="235" x2="624" y2="238" stroke="#2C3E50" strokeWidth="2.5" />
        {/* Hydraulic shear / crusher at tip */}
        <polygon points="624,235 614,238 624,241" fill="#B93829" />
      </g>
      <T x="716" y="233" fontSize="6.5" fontWeight="700">HRD-01</T>
      <T x="716" y="241" fontSize="5" fill="#666">CAT 340 UHD (28m SHEAR)</T>

      {/* EXC-02: Secondary Processing Excavator with Sorting Grapple */}
      <g stroke={INK} strokeWidth="1">
        <rect x="745" y="196" width="20" height="14" fill="#2C3E50" rx="2" />
        <rect x="749" y="198" width="12" height="10" fill="#F2B705" />
        <line x1="752" y1="203" x2="732" y2="210" stroke="#2C3E50" strokeWidth="2.2" />
        <circle cx="730" cy="211" r="2.2" fill="#B93829" />
      </g>
      <T x="769" y="202" fontSize="6.5" fontWeight="700">EXC-02</T>
      <T x="769" y="210" fontSize="5" fill="#666">PULVERIZER / LOAD</T>

      {/* DUST-01: Dust Suppression Water Mist Cannon */}
      <g stroke={INK} strokeWidth="0.8">
        <circle cx="648" cy="198" r="4" fill="#3F6E9A" />
        <rect x="646" y="195" width="6" height="5" fill="#fff" />
        {/* Mist plume spraying toward bite face */}
        <path d="M644 197 Q 630 194 618 205" fill="none" stroke="#3F6E9A" strokeWidth="1.3" strokeDasharray="2 2" />
        <path d="M644 199 Q 628 202 616 214" fill="none" stroke="#3F6E9A" strokeWidth="1.1" strokeDasharray="2 2" />
      </g>
      <T x="656" y="199" fontSize="5.5" fill="#3F6E9A" fontWeight="700">DUST CANNON DC-40</T>

      {/* Stockpiles & Roll-Off Containers (Cambridge Yard) */}
      <ellipse cx="815" cy="199" rx="20" ry="10" fill="url(#gravel)" stroke={INK} strokeWidth="1" />
      <T x="815" y="198" fontSize="5" textAnchor="middle" fontWeight="700">CRUSHED CONCRETE</T>
      <T x="815" y="205" fontSize="4.2" textAnchor="middle">RECYCLE STOCKPILE</T>

      <ellipse cx="866" cy="199" rx="18" ry="9.5" fill="url(#earth)" stroke={INK} strokeWidth="1" />
      <T x="866" y="198" fontSize="5" textAnchor="middle" fontWeight="700">MASONRY SPOIL</T>
      <T x="866" y="205" fontSize="4.2" textAnchor="middle">BRICK DEBRIS</T>

      <rect x="800" y="218" width="34" height="13" fill="#7F8C8D" stroke={INK} strokeWidth="1" />
      <T x="817" y="226.5" fontSize="4.8" textAnchor="middle" fill="#fff" fontWeight="700">SCRAP REBAR 01</T>

      <rect x="840" y="218" width="34" height="13" fill="#5D6D7E" stroke={INK} strokeWidth="1" />
      <T x="857" y="226.5" fontSize="4.8" textAnchor="middle" fill="#fff" fontWeight="700">METALS 02</T>

      {/* ---------- 4. Zone 4: Huntington Apartments Civil Substructure & Soil Strata ---------- */}
      {/* Outer Excavation Pit Boundary */}
      <polygon
        points="535,342 905,342 905,482 535,482"
        fill="url(#sand)"
        stroke={INK}
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      {/* Terracotta cut clay embankment fringe */}
      <polygon
        points="538,345 902,345 895,359 548,359"
        fill="#D35400"
        fillOpacity="0.45"
        stroke="#A04000"
        strokeWidth="0.8"
      />
      <T x="720" y="354" fontSize="5.2" textAnchor="middle" fill="#78281F" fontWeight="700">
        TERRACOTTA CUT CLAY EMBANKMENT (BATTER 1:1)
      </T>

      {/* Compacted Yellow Sand Subgrade Bedding */}
      <rect x="548" y="362" width="344" height="113" fill="#FDFEFE" fillOpacity="0.75" stroke={INK} strokeWidth="1" strokeDasharray="4 2" />
      <T x="560" y="372" fontSize="5.8" fontWeight="700" fill={INK}>FORMATION RL 88.50 (YELLOW SAND SUBGRADE)</T>

      {/* Poured Reinforced Concrete Foundation Slab (Grid A-D / 1-3) */}
      <rect x="565" y="381" width="210" height="83" fill="url(#concrete)" stroke={INK} strokeWidth="1.6" />
      <rect x="565" y="381" width="130" height="47" fill="#BDC3C7" fillOpacity="0.65" stroke={ACCENT} strokeWidth="1.4" />
      <T x="630" y="402" fontSize="6.2" textAnchor="middle" fontWeight="700" fill={INK}>CURED SLAB BAY 01</T>
      <T x="630" y="411" fontSize="4.8" textAnchor="middle" fill="#444">250mm RC SLAB (POURED)</T>

      <rect x="565" y="428" width="130" height="36" fill="#EAEDED" stroke={INK} strokeWidth="1" strokeDasharray="3 2" />
      <T x="630" y="448" fontSize="5.2" textAnchor="middle" fill="#666">BAY 02 (REBAR TIED)</T>

      {/* Structural Grid lines and Column Bases */}
      <line x1="565" y1="381" x2="775" y2="381" stroke={INK} strokeWidth="0.6" strokeDasharray="4 2" />
      <line x1="565" y1="428" x2="775" y2="428" stroke={INK} strokeWidth="0.6" strokeDasharray="4 2" />
      <line x1="565" y1="464" x2="775" y2="464" stroke={INK} strokeWidth="0.6" strokeDasharray="4 2" />
      <line x1="565" y1="381" x2="565" y2="464" stroke={INK} strokeWidth="0.6" strokeDasharray="4 2" />
      <line x1="695" y1="381" x2="695" y2="464" stroke={INK} strokeWidth="0.6" strokeDasharray="4 2" />
      <line x1="775" y1="381" x2="775" y2="464" stroke={INK} strokeWidth="0.6" strokeDasharray="4 2" />

      {/* Grid bubble markers */}
      <circle cx="565" cy="377" r="3.2" fill="#fff" stroke={INK} strokeWidth="0.7" />
      <T x="565" y="379.2" fontSize="4.2" textAnchor="middle" fontWeight="700">A</T>
      <circle cx="695" cy="377" r="3.2" fill="#fff" stroke={INK} strokeWidth="0.7" />
      <T x="695" y="379.2" fontSize="4.2" textAnchor="middle" fontWeight="700">B</T>
      <circle cx="775" cy="377" r="3.2" fill="#fff" stroke={INK} strokeWidth="0.7" />
      <T x="775" y="379.2" fontSize="4.2" textAnchor="middle" fontWeight="700">C</T>

      {/* TC-01: Tower Crane Base & Mast */}
      <g stroke={INK} strokeWidth="1">
        <rect x="805" y="388" width="22" height="22" fill="#F4D03F" strokeWidth="1.4" />
        <line x1="805" y1="388" x2="827" y2="410" stroke={INK} strokeWidth="0.8" />
        <line x1="805" y1="410" x2="827" y2="388" stroke={INK} strokeWidth="0.8" />
        <circle cx="816" cy="399" r="3.8" fill="#E74C3C" />
        {/* Crane slewing radius */}
        <circle cx="816" cy="399" r="34" fill="none" stroke={ACCENT} strokeWidth="0.8" strokeDasharray="4 3" opacity="0.6" />
      </g>
      <T x="816" y="420" fontSize="5.8" textAnchor="middle" fontWeight="700">TC-01</T>
      <T x="816" y="427" fontSize="4.3" textAnchor="middle" fill="#666">POTAIN MDT 219 (R=42m)</T>

      {/* PIL-01: CFA Continuous Flight Auger Piling Rig */}
      <g stroke={INK} strokeWidth="0.8">
        <rect x="845" y="438" width="24" height="14" fill="#F39C12" />
        <rect x="838" y="441" width="8" height="8" fill="#2C3E50" />
        <line x1="857" y1="435" x2="857" y2="454" stroke="#2C3E50" strokeWidth="2.3" />
      </g>
      <T x="857" y="460" fontSize="4.8" textAnchor="middle" fontWeight="700">PIL-01</T>
      <T x="857" y="466" fontSize="3.8" textAnchor="middle" fill="#666">AUGER RIG</T>

      {/* Huntington Apartments Drafting Title Callout */}
      <rect x="550" y="468" width="155" height="16" fill="#FFFFFF" stroke={INK} strokeWidth="0.8" />
      <T x="627" y="476" fontSize="6.2" textAnchor="middle" fontWeight="700" fill={INK}>HUNTINGTON APARTMENTS</T>
      <T x="627" y="482" fontSize="4.6" textAnchor="middle" fill={ACCENT} fontWeight="700">CIVIL SUBSTRUCTURE & MULTI-TONE STRATA</T>

      {/* Perimeter Dust & Acoustic Screen Hoarding along East Corridor */}
      <line x1="915" y1="120" x2="915" y2="490" stroke={POWER} strokeWidth="1.5" strokeDasharray="6 3" />
      <T x="922" y="300" fontSize="6.5" fill={POWER} transform="rotate(90 922 300)">3.0m DUST & ACOUSTIC SCREEN HOARDING</T>
      <T x="938" y="300" fontSize="7.5" fill={INK} transform="rotate(90 938 300)" letterSpacing="2">S. DONAHUE DR (PUBLIC ROAD)</T>

      {/* Preserved campus trees along eastern boundary */}
      {[
        [900, 130, 'TPZ-01'],
        [900, 240, 'TPZ-02'],
        [900, 440, 'TPZ-03'],
      ].map(([x, y, id]) => (
        <g key={id}>
          <circle cx={x} cy={y} r="14" fill="none" stroke="#D96B1F" strokeWidth="0.9" strokeDasharray="3 3" />
          <circle cx={x} cy={y} r="10" fill="rgba(74,124,89,0.2)" stroke={GREEN} strokeWidth="1.1" />
          <T x={x} y={y + 2.5} fontSize="5" textAnchor="middle" fill={GREEN} fontWeight="700">{id}</T>
        </g>
      ))}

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

      {/* ---------- Hoarding, Gate 1, Gate 2, wheel wash ---------- */}
      <path d="M470 490 H 62 V 62 L 758 56 L 938 118 L 942 490 H 770 M730 490 H 530" fill="none" stroke={INK} strokeWidth="3.2" strokeLinejoin="miter" />
      <path d="M470 490 H 62 V 62 L 758 56 L 938 118 L 942 490 H 770 M730 490 H 530" fill="none" stroke="#FBFAF6" strokeWidth="1" strokeDasharray="2 5" />
      <T x="800" y="482" fontSize="7">2.4 m SITE HOARDING</T>

      {/* Gate 1 (Civil Site Access) */}
      <g fill="none" stroke={INK} strokeWidth="1">
        <path d="M470 490 L 470 462 M530 490 L 530 462" strokeWidth="2.4" />
        <path d="M470 462 A 28 28 0 0 1 498 490" strokeDasharray="3 2" />
        <path d="M530 462 A 28 28 0 0 0 502 490" strokeDasharray="3 2" />
      </g>
      <rect x="482" y="436" width="36" height="20" fill="#fff" stroke={INK} strokeWidth="1.2" />
      <T x="500" y="449" fontSize="6.5" textAnchor="middle" fontWeight="700">WHEEL WASH</T>
      <T x="500" y="508" fontSize="7" textAnchor="middle" fontWeight="700" fill={INK} stroke="#FBFAF6" strokeWidth="0.1">GATE 1 (CIVIL ACCESS)</T>

      {/* Gate 2 (Demolition Haul Access with High-Vis Track-Out Pad) */}
      <g fill="none" stroke={INK} strokeWidth="1">
        <path d="M730 490 L 730 465 M770 490 L 770 465" strokeWidth="2.4" />
        <path d="M730 465 A 20 20 0 0 1 750 490" strokeDasharray="3 2" />
        <path d="M770 465 A 20 20 0 0 0 750 490" strokeDasharray="3 2" />
      </g>
      <rect x="732" y="445" width="36" height="22" fill="url(#yellowgrid)" stroke="#B7950B" strokeWidth="1.2" />
      <T x="750" y="458" fontSize="5.5" textAnchor="middle" fontWeight="700" fill="#7D6608">TRACK-OUT PAD</T>
      <T x="750" y="508" fontSize="7" textAnchor="middle" fontWeight="700" fill={INK} stroke="#FBFAF6" strokeWidth="0.1">GATE 2 (DEMO HAUL EXIT)</T>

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
      label: 'FIXED CCTV CAMERA',
      sym: (
        <g stroke={WATER}>
          <circle cx="17" cy="0" r="4.5" fill="#fff" strokeWidth="1.2" />
          <circle cx="17" cy="0" r="1.8" fill={WATER} />
          <path d="M 17 0 L 29 -5 L 29 5 Z" fill="rgba(63,110,154,0.2)" strokeWidth="0.8" strokeDasharray="2 1" />
        </g>
      ),
    },
    {
      label: 'STRUCTURE TO DEMOLISH',
      sym: <rect x="0" y="-5" width="34" height="10" fill="url(#demohatch)" stroke={INK} strokeWidth="1" />,
    },
    {
      label: 'DEMO EXCLUSION ZONE',
      sym: <line x1="0" y1="0" x2="34" y2="0" stroke={ACCENT} strokeWidth="1.5" strokeDasharray="6 3" />,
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
      <T x="700" y="600" fontSize="9" fontWeight="700">MULTI-SITE CLEARANCE & SUBSTRUCTURE</T>
      <T x="700" y="624" fontSize="7.5">CIVIL (DUAL-CAM) + SPIDLE + CAMBRIDGE + HUNTINGTON</T>
      <T x="700" y="648" fontSize="7">DWG NO. SDS-AU-004   REV 2</T>
      <T x="700" y="658" fontSize="7">4 SITES, 5 SYNCHRONIZED FEEDS</T>
      <T x="850" y="648" fontSize="7">OCT 2026 - PRESENT</T>
      <T x="850" y="658" fontSize="7" fill={ACCENT}>UNIFIED SYNTHESIS PLATFORM</T>
    </g>
  );
}

export default function SiteMap({ onSelectZone }) {
  const navigate = useNavigate();
  const [hovered, setHovered] = useState(null);
  const statuses = useSiteStatus();
  const point = (id) => setHovered(id);

  const handleSelect = (z) => {
    if (onSelectZone) {
      onSelectZone(z);
    } else {
      navigate(`/site/${z.id}`);
    }
  };

  const openCameraZone = (c) => navigate(`/site/${c.site}/insights`);

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans">
      <header>
        <div className="max-w-[1600px] mx-auto px-10 py-4 grid grid-cols-[1fr_auto_1fr] items-center gap-3">
          <div className="flex items-center gap-3 w-fit rounded-full bg-panel border border-line pl-3 pr-5 py-1.5">
            <img src={logo} alt="Accenture Logo" className="h-9 w-auto object-contain flex-shrink-0 rounded-xl" />
            <h1 className="text-[17px] font-bold leading-tight">Emilio</h1>
          </div>
          <PageToggle current="map" />
          <HeaderClock />
        </div>
      </header>

      <main className="flex-1 px-10 pt-2 pb-6 max-w-[1600px] mx-auto w-full space-y-4">
        {/* The map is one self-explaining card: title and hint on the left, zone status key on the right */}
        <div className="w-fit max-w-full mx-auto">
        <div className="bg-panel border border-line rounded-xl p-3 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-1 pb-3">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-lg font-bold text-ink">Site plan</h2>
              <Hint>Click a zone to open its overview</Hint>
            </div>
            <div className="flex flex-wrap gap-4 text-xs font-semibold text-muted">
              {STATUS_KEY.map((k) => (
                <span key={k.id} className="flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full" style={{ background: STATUS_COLOUR[k.id] }} />
                  {k.label}
                </span>
              ))}
            </div>
          </div>
          {/* Width = (screen height - top bar - card header - padding) x drawing ratio 1000:680, so the whole drawing fits without scrolling */}
          <svg viewBox="0 0 1000 680" className="block w-[calc((100vh-196px)*1000/680)] min-w-[600px] max-w-full h-auto" role="group" aria-label="Construction site layout plan">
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
              <pattern id="demohatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="8" stroke="#B93829" strokeWidth="1.2" opacity="0.65" />
                <line x1="0" y1="0" x2="8" y2="0" stroke="#B93829" strokeWidth="0.6" opacity="0.35" />
              </pattern>
              <pattern id="yellowgrid" width="6" height="6" patternUnits="userSpaceOnUse">
                <rect width="6" height="6" fill="#F4D03F" />
                <line x1="0" y1="0" x2="6" y2="6" stroke="#B7950B" strokeWidth="0.8" />
                <line x1="6" y1="0" x2="0" y2="6" stroke="#B7950B" strokeWidth="0.8" />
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
                      onClick={() => handleSelect(z)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          handleSelect(z);
                        }
                      }}
                      onMouseEnter={() => point(z.id)}
                      onMouseLeave={() => point(null)}
                      onFocus={() => point(z.id)}
                      onBlur={() => point(null)}
                    >
                      <Hit zone={z} active={isActive} />
                      <Tag zone={z} index={i} active={isActive} status={statuses[z.id]} />
                    </g>
                  );
                })}

                {/* Fixed CCTV camera stations with FOV cones, above the sites so each can be clicked */}
                {CAMERA_STATIONS.map((c) => (
                  <g
                    key={c.label}
                    role="button"
                    tabIndex={0}
                    aria-label={`Open ${c.label} insights`}
                    className="cursor-pointer outline-none"
                    onClick={() => openCameraZone(c)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        openCameraZone(c);
                      }
                    }}
                    onMouseEnter={() => point(c.site)}
                    onMouseLeave={() => point(null)}
                    onFocus={() => point(c.site)}
                    onBlur={() => point(null)}
                  >
                    <title>{`${c.label}: open insights`}</title>
                    {/* Larger invisible target than the marker itself */}
                    <circle cx={c.x} cy={c.y - 4} r="14" fill="transparent" />
                    <CameraStation x={c.x} y={c.y} angle={c.angle} label={c.label} active={hovered === c.site} />
                  </g>
                ))}
              </g>
            </g>

            <SheetFrame />
          </svg>
        </div>
        </div>
      </main>
    </div>
  );
}

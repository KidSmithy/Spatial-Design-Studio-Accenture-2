import React from 'react';
import { Link } from 'react-router-dom';

const PAGES = [
  { id: 'map', label: 'Site Map', to: '/' },
  { id: 'clearance', label: 'Site Overview', to: '/clearance' },
];

// [ Site Map | Site Overview ] in the top bar of the site map and the all-sites Clearance page
export default function PageToggle({ current }) {
  return (
    <nav aria-label="Pages" className="flex items-center gap-1 p-1 rounded-full bg-panel border border-line text-sm font-sans">
      {PAGES.map(({ id, label, to }) =>
        id === current ? (
          <span key={id} aria-current="page" className="px-4 py-2 rounded-full font-semibold bg-ink text-white">
            {label}
          </span>
        ) : (
          <Link key={id} to={to} className="px-4 py-2 rounded-full font-semibold text-muted hover:text-accent-ink hover:bg-lavender/40 transition">
            {label}
          </Link>
        ),
      )}
    </nav>
  );
}

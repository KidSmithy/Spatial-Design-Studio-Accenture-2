import { useEffect, useState } from 'react';
import { api } from './api';
import { SITE_ZONES } from './constants/zones';
import { evaluate, needsRto, toZones } from './clearanceModel.js';

// One colour status per site for the Site Map, using the same rules as the Site Overview:
//   'need'     - any of its camera views needs an RTO
//   'clearing' - otherwise, any view is still clearing
//   'verified' - every view is verified
// A site that is still loading or failed to load is left out, so the map shows it uncoloured.
export function siteStatus(timeline, now = new Date()) {
  const data = toZones(timeline);
  const views = data.zones.map((zone) => evaluate(zone, data, now));
  if (!views.length) return null;
  if (views.some(needsRto)) return 'need';
  if (views.every((v) => v.status === 'verified')) return 'verified';
  return 'clearing';
}

export default function useSiteStatus() {
  const [statuses, setStatuses] = useState({});

  useEffect(() => {
    let live = true;
    SITE_ZONES.forEach((z) => {
      api(`/api/timeline?zone=${encodeURIComponent(z.id)}`).then(
        (timeline) => {
          if (live) setStatuses((s) => ({ ...s, [z.id]: siteStatus(timeline) }));
        },
        () => {} // no colour for this site; the map still works
      );
    });
    return () => {
      live = false;
    };
  }, []);

  return statuses;
}

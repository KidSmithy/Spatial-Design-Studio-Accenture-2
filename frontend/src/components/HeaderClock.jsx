import React, { useEffect, useState } from 'react';

// Current date and time for the top bar (Site Map and Site Overview). Refreshes once a minute.
const FORMAT = new Intl.DateTimeFormat('en-GB', {
  weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

export default function HeaderClock() {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const tick = setInterval(() => setNow(new Date()), 60000);
    return () => clearInterval(tick);
  }, []);

  return (
    <time dateTime={now.toISOString()} className="hidden md:block justify-self-end rounded-full bg-panel border border-line px-4 py-2 text-sm font-medium text-ink">
      {FORMAT.format(now)}
    </time>
  );
}

import { useEffect, useState } from 'react';

// How far the page has been scrolled:
//   tint     0 at the very top, rising to 1 after the first `tintAfterPx` pixels (used to colour the top bar)
//   progress 0 at the top of the page, 1 at the very bottom (used for the progress line)
export default function useScrollProgress(tintAfterPx = 240) {
  const [state, setState] = useState({ tint: 0, progress: 0 });

  useEffect(() => {
    let frame = null;
    const measure = () => {
      frame = null;
      const y = window.scrollY;
      const max = document.documentElement.scrollHeight - window.innerHeight;
      setState({
        tint: Math.min(1, y / tintAfterPx),
        progress: max > 0 ? Math.min(1, y / max) : 0,
      });
    };
    // At most one measurement per screen refresh, however fast the user scrolls
    const onScroll = () => {
      if (frame === null) frame = window.requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
      if (frame !== null) window.cancelAnimationFrame(frame);
    };
  }, [tintAfterPx]);

  return state;
}

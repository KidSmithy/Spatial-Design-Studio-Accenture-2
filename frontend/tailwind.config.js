/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      // Redesign palette (muted violet + black + amber). Same token names as before, so every page picks it up.
      colors: {
        canvas: '#E9E8EC',   // page background (soft grey)
        panel: '#FFFFFF',    // cards / panels
        line: '#E4E2E8',     // hairline borders
        ink: '#1E1D24',      // primary text, black cards and the top bar
        muted: '#5E5C66',    // secondary text (darkened for readability)
        accent: '#5B4A9E',   // brand: muted violet
        lavender: '#C7BEF0', // light violet: buttons on black, logo mark
        concrete: '#9E9B93', // neutral accent
        positive: '#3F7A55', // verified (green)
        warn: '#E39B2D',     // needs an RTO (amber)
        critical: '#B93829', // rust
        // Darker text shades: 4.5:1 or better on panel and canvas
        'accent-ink': '#3E3270',
        'warn-ink': '#8A5A10',
        'positive-ink': '#2F6A47',
        'muted-ink': '#5E5C66',
      },
      // Smallest text size raised from 12px to 13px so labels stay readable
      fontSize: {
        xs: ['13px', '18px'],
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', 'system-ui', 'sans-serif'],
      },
      // Grey hatching for "unsure" statuses. Use ink text on it: muted text falls below 4.5:1 on the darker stripe.
      backgroundImage: ({ theme }) => ({
        hatch: `repeating-linear-gradient(135deg, ${theme('colors.canvas')} 0 6px, ${theme('colors.line')} 6px 8px)`,
      }),
    },
  },
  plugins: [],
};

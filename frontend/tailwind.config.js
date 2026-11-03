/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      // "Concrete & Warm Wood" palette
      colors: {
        canvas: '#F7F6F2',   // page background (warm alabaster)
        panel: '#FFFFFF',    // cards / panels
        line: '#E2E0D8',     // hairline borders
        ink: '#1F1E1B',      // primary text (deep charcoal)
        muted: '#78756E',    // secondary text (warm gray)
        accent: '#C85A32',   // primary accent: data / KPIs (burnt ochre)
        concrete: '#9E9B93', // secondary accent (raw concrete)
        positive: '#4A7C59', // muted sage
        warn: '#D99B26',     // amber
        critical: '#B93829', // rust
        // Darker text shades: 4.5:1 or better on panel, canvas and their own /10 tints
        'accent-ink': '#AD4E2B',
        'warn-ink': '#8F6619',
        'muted-ink': '#6D6B64',
      },
      // Grey hatching for "unsure" statuses. Use ink text on it: muted text falls below 4.5:1 on the darker stripe.
      backgroundImage: ({ theme }) => ({
        hatch: `repeating-linear-gradient(135deg, ${theme('colors.canvas')} 0 6px, ${theme('colors.line')} 6px 8px)`,
      }),
    },
  },
  plugins: [],
};

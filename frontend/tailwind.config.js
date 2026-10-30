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
      },
    },
  },
  plugins: [],
};

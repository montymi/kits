/**
 * The montymi design system as a Tailwind 3 preset: its type, corners, shadow and semantic
 * colours. An app adds it with `presets: [designSystem]` and imports `tokens.css`, which
 * holds the values these names read (`--c-*`). Use the names, never palette shades.
 */

/** @type {import('tailwindcss').Config} */
export default {
  content: [],
  // Button (index.tsx) builds its class as `btn-${variant}`, which Tailwind cannot read in the
  // source: an app whose own screens never spell these out would get buttons with no style.
  safelist: ['btn', 'btn-sm', 'btn-primary', 'btn-secondary', 'btn-quiet'],
  theme: {
    extend: {
      // Newsreader for page titles, IBM Plex Sans for all of the UI, IBM Plex Mono for every
      // number compared. The app's page loads the fonts.
      fontFamily: {
        sans: ['"IBM Plex Sans"', '"Helvetica Neue"', 'Arial', 'sans-serif'],
        serif: ['Newsreader', '"Iowan Old Style"', 'Georgia', 'serif'],
        display: ['Newsreader', '"Iowan Old Style"', 'Georgia', 'serif'],
        mono: ['"IBM Plex Mono"', 'ui-monospace', '"SF Mono"', 'Menlo', 'monospace'],
      },
      // The bigger the thing, the rounder: `sm` for badges, `md` for wells and fields, `xl` for
      // cards, `2xl` for sheets. `full` is for what you press (buttons, chips), avatars and dots.
      borderRadius: {
        sm: '6px',
        DEFAULT: '8px',
        md: '12px',
        lg: '12px',
        xl: '18px',
        '2xl': '24px',
        '3xl': '28px',
      },
      // Two depths: `card` for a surface resting on the page, `float` for one above it.
      boxShadow: {
        DEFAULT: 'none',
        sm: 'none',
        md: 'var(--shadow-float)',
        lg: 'var(--shadow-float)',
        xl: 'var(--shadow-float)',
        '2xl': 'var(--shadow-float)',
        card: 'var(--shadow-card)',
        float: 'var(--shadow-float)',
      },
      // Semantic tokens (tokens.css :root).
      colors: {
        surface: 'rgb(var(--c-surface) / <alpha-value>)',
        raised: 'rgb(var(--c-raised) / <alpha-value>)',
        inset: 'rgb(var(--c-inset) / <alpha-value>)',
        line: 'rgb(var(--c-line) / <alpha-value>)',
        'line-strong': 'rgb(var(--c-line-strong) / <alpha-value>)',
        ink: 'rgb(var(--c-ink) / <alpha-value>)',
        'ink-soft': 'rgb(var(--c-ink-soft) / <alpha-value>)',
        muted: 'rgb(var(--c-muted) / <alpha-value>)',
        accent: 'rgb(var(--c-accent) / <alpha-value>)',
        'accent-soft': 'rgb(var(--c-accent-soft) / <alpha-value>)',
        'on-accent': 'rgb(var(--c-on-accent) / <alpha-value>)',
        markup: 'rgb(var(--c-bad) / <alpha-value>)',
        'on-markup': 'rgb(var(--c-on-markup) / <alpha-value>)',
        highlight: 'rgb(var(--c-warn) / <alpha-value>)',
        good: 'rgb(var(--c-good) / <alpha-value>)',
        bad: 'rgb(var(--c-bad) / <alpha-value>)',
        warn: 'rgb(var(--c-warn) / <alpha-value>)',
        time: 'rgb(var(--c-time) / <alpha-value>)',
      },
    },
  },
  plugins: [],
};

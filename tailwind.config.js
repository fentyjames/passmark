/** @type {import('tailwindcss').Config} */
// Verbatim port of the inline `tailwind.config` that used to live in
// templates/base.html. See docs/superpowers/specs/2026-09-02-slice-2-tailwind-static-css-design.md
module.exports = {
  content: ['templates/**/*.html', 'static/js/**/*.js'],
  theme: {
    extend: {
      colors: {
        bg: '#f3f4f6',
        surface: '#ffffff',
        surf2: '#f9fafb',
        border: '#e5e7eb',
        border2: '#d1d5db',
        sky: '#1d4ed8',
        // green / amber / muted darkened for WCAG AA in light theme (a11y slice 3c-ii,
        // 2026-09-02): #15803d->#0f7038, #b45309->#9a4708, #6b7280->#63697a.
        // Dark / contrast / children / elderly remap these via base.html, so the change
        // is light-theme only.
        green: '#0f7038',
        amber: '#9a4708',
        success: '#0f7038',
        warning: '#9a4708',
        error: '#b91c1c',
        text: '#111827',
        muted: '#63697a',
        muted2: '#4b5563',
        'success-subtle': 'var(--t-success-bg)',
        'warning-subtle': 'var(--t-warning-bg)',
        'error-subtle':   'var(--t-error-bg)',
        'scrim':          'var(--t-scrim)',
        'on-grad':        'var(--t-on-grad)',
        'on-grad-muted':  'var(--t-on-grad-muted)',
      },
      borderRadius: {
        control: 'var(--r-control)',
        card:    'var(--r-card)',
      },
      fontFamily: {
        display: ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
        body: ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
        mono: ['Consolas', '"Cascadia Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  // Defensive only — classes that live solely in JS map values (static/js/dashboard/audit.js)
  // or the base.html inline <style> remap block. The content globs above already cover them;
  // this is belt-and-suspenders. See spec §4.
  safelist: [
    'text-red-400', 'text-rose-500', 'bg-rose-500',
    'bg-rose-500/10', 'text-rose-500/10',
    'bg-sky/10', 'bg-green/10', 'bg-amber/10', 'bg-border/10',
    'text-sky', 'text-green', 'text-amber',
    'hover:text-sky',
    'bg-success-subtle', 'bg-warning-subtle', 'bg-error-subtle',
    'bg-scrim', 'text-on-grad', 'text-on-grad-muted',
    'rounded-control', 'rounded-card',
  ],
  plugins: [],
};

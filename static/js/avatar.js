/* Shared avatar helpers: deterministic name -> color, initials.
   See DESIGN_SYSTEM.md "Avatars" section. No dependencies — usable from any
   inline Alpine expression as window.AlAvatar. */
(function () {
  // Fixed, literal-hex palette (not var(--t-*)): guarantees AA-safe white
  // text on the fill across all 6 themes without per-theme retuning, same
  // reasoning as .al-btn-primary/.al-btn-danger (DESIGN_SYSTEM.md §10).
  const PALETTE = [
    '#1d4ed8', '#0f766e', '#b91c1c', '#7c3aed',
    '#c2410c', '#0e7490', '#a21caf', '#15803d',
  ];

  function hash(str) {
    let h = 0;
    for (let i = 0; i < str.length; i++) {
      h = (h * 31 + str.charCodeAt(i)) | 0;
    }
    return Math.abs(h);
  }

  function colorFor(name) {
    const key = (name || '').trim() || '?';
    return PALETTE[hash(key) % PALETTE.length];
  }

  function initials(name, size) {
    const parts = (name || '').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return '';
    if (size === 'xs') return parts[0][0].toUpperCase();
    return parts.slice(0, 2).map(p => p[0].toUpperCase()).join('');
  }

  window.AlAvatar = { colorFor, initials, PALETTE };
})();

/* PassMark Online — client mirror of apps/lessons/delivery_policy.py
   select_tier(). Kept in lockstep manually; the server (deliver/ API) is
   authoritative for the actual URL served — this only avoids a round-trip
   before deciding which tier to request. */
(function () {
  const TIER_ORDER = ['hd', 'sd', 'low', 'audio'];

  function selectTier(availableTiers, requested, hasTranscript) {
    const available = new Set(availableTiers || []);
    let want = requested === 'auto' ? 'sd' : requested;
    if (!TIER_ORDER.includes(want) && want !== 'text') want = 'sd';
    if (want === 'text') return hasTranscript ? 'text' : fallback(available, hasTranscript);
    const start = TIER_ORDER.indexOf(want);
    for (let i = start; i < TIER_ORDER.length; i++) {
      if (available.has(TIER_ORDER[i])) return TIER_ORDER[i];
    }
    return null;
  }

  function fallback(available, hasTranscript) {
    for (const t of TIER_ORDER) if (available.has(t)) return t;
    return hasTranscript ? 'text' : null;
  }

  window.AlDeliveryPolicy = { selectTier, TIER_ORDER };
})();

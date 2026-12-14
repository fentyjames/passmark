/* Course carousel for the signed-out pages (templates/index.html).
 *
 *   <div data-carousel>
 *     <div data-carousel-track tabindex="0"> …cards… </div>
 *     <button data-carousel-prev> <button data-carousel-toggle> <button data-carousel-next>
 *   </div>
 *
 * The track is a native horizontal scroller with scroll-snap, so touch, wheel,
 * keyboard and "no JavaScript" all work without this file. This adds:
 *   - auto-advance: the row moves one card to the left every few seconds and
 *     returns to the start after the last card;
 *   - mouse drag with a short glide to the nearest card on release;
 *   - previous / next / pause buttons.
 * Auto-advance stops while the pointer or keyboard focus is on the carousel,
 * while it is off screen or the tab is hidden, after the visitor pauses it,
 * and entirely under prefers-reduced-motion (WCAG 2.2.2).
 */
(function () {
  'use strict';

  var AUTO_MS = 4500;      // rest between automatic moves
  var STEP_MS = 620;       // one card, eased
  var GLIDE_MS = 460;      // settle after a drag
  var DRAG_SLOP = 6;       // px before a press becomes a drag (clicks stay clicks)
  var reduce = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };

  function easeOutCubic(p) { return 1 - Math.pow(1 - p, 3); }
  function easeInOutCubic(p) { return p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2; }

  function init(root) {
    var track = root.querySelector('[data-carousel-track]');
    if (!track || track.children.length === 0) return;
    var prev = root.querySelector('[data-carousel-prev]');
    var next = root.querySelector('[data-carousel-next]');
    var toggle = root.querySelector('[data-carousel-toggle]');
    var controls = root.querySelector('[data-carousel-controls]');
    var sign = getComputedStyle(track).direction === 'rtl' ? -1 : 1;   // RTL scrollLeft runs negative

    var raf = 0, timer = 0;
    var userPaused = false, hovering = false, focused = false, dragging = false, onScreen = true;

    function max() { return Math.max(0, track.scrollWidth - track.clientWidth); }
    function pos() { return track.scrollLeft * sign; }
    function setPos(x) { track.scrollLeft = x * sign; }
    function clamp(x) { return Math.min(max(), Math.max(0, x)); }

    // Scroll offsets at which a card sits flush with the leading edge.
    function points() {
      var items = track.children, first = items[0], out = [], m = max();
      for (var i = 0; i < items.length; i++) {
        var x = sign === 1
          ? items[i].offsetLeft - first.offsetLeft
          : (first.offsetLeft + first.offsetWidth) - (items[i].offsetLeft + items[i].offsetWidth);
        x = Math.min(m, Math.max(0, Math.round(x)));
        if (!out.length || out[out.length - 1] !== x) out.push(x);
      }
      return out;
    }
    function nearest(x) {
      var p = points(), best = p[0];
      for (var i = 1; i < p.length; i++) if (Math.abs(p[i] - x) < Math.abs(best - x)) best = p[i];
      return best;
    }

    function stopAnim() {
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      track.classList.remove('is-animating');
    }
    function animateTo(target, ms, ease) {
      stopAnim();
      target = clamp(target);
      var from = pos();
      if (reduce.matches || !ms || Math.abs(target - from) < 1) { setPos(target); sync(); return; }
      track.classList.add('is-animating');      // snap off, or the browser fights each frame
      var t0 = performance.now();
      ease = ease || easeInOutCubic;
      (function frame(now) {
        var p = Math.min(1, (now - t0) / ms);
        setPos(from + (target - from) * ease(p));
        if (p < 1) { raf = requestAnimationFrame(frame); return; }
        raf = 0;
        setPos(target);
        track.classList.remove('is-animating');
        sync();
      })(t0);
    }

    function step(dir, loop) {
      var p = points(), cur = pos(), i, target = null;
      if (dir > 0) {
        for (i = 0; i < p.length; i++) if (p[i] > cur + 4) { target = p[i]; break; }
        if (target === null) { if (!loop) return; target = 0; }
      } else {
        for (i = p.length - 1; i >= 0; i--) if (p[i] < cur - 4) { target = p[i]; break; }
        if (target === null) return;
      }
      // the long trip back to the first card takes a little longer than one card
      animateTo(target, target === 0 && dir > 0 && cur > 4 ? STEP_MS * 1.5 : STEP_MS);
    }

    function sync() {
      var m = max(), cur = pos(), scrollable = m > 4;
      if (controls) controls.hidden = !scrollable;
      if (prev) prev.disabled = cur <= 2;
      if (next) next.disabled = cur >= m - 2;
      if (toggle) toggle.hidden = reduce.matches;
      root.classList.toggle('is-scrollable', scrollable);
    }

    function canAuto() {
      return !userPaused && !hovering && !focused && !dragging && onScreen &&
             !document.hidden && !reduce.matches && max() > 4;
    }
    function tick() { if (canAuto() && !raf) step(1, true); }
    function startTimer() { clearInterval(timer); timer = setInterval(tick, AUTO_MS); }

    if (prev) prev.addEventListener('click', function () { step(-1, false); startTimer(); });
    if (next) next.addEventListener('click', function () { step(1, false); startTimer(); });
    if (toggle) toggle.addEventListener('click', function () {
      userPaused = !userPaused;
      toggle.setAttribute('aria-pressed', userPaused ? 'true' : 'false');
      toggle.setAttribute('aria-label', userPaused ? toggle.dataset.labelPlay : toggle.dataset.labelPause);
      root.classList.toggle('is-paused', userPaused);
    });

    root.addEventListener('pointerenter', function (e) { if (e.pointerType === 'mouse') hovering = true; });
    root.addEventListener('pointerleave', function () { hovering = false; });
    root.addEventListener('focusin', function () { focused = true; });
    root.addEventListener('focusout', function (e) { if (!root.contains(e.relatedTarget)) focused = false; });
    // a finger on the row: leave it alone for a while
    track.addEventListener('touchstart', function () { stopAnim(); startTimer(); }, { passive: true });
    track.addEventListener('wheel', function () { stopAnim(); startTimer(); }, { passive: true });

    track.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      e.preventDefault();
      step((e.key === 'ArrowRight' ? 1 : -1) * sign, false);
    });

    // ── mouse / pen drag ──
    var startX = 0, startPos = 0, moved = false, pointerId = null, samples = [];
    track.addEventListener('pointerdown', function (e) {
      if (e.pointerType === 'touch' || e.button !== 0 || max() <= 4) return;
      pointerId = e.pointerId; startX = e.clientX; moved = false; samples = [];
      stopAnim();
      startPos = pos();
    });
    track.addEventListener('pointermove', function (e) {
      if (e.pointerId !== pointerId) return;
      var dx = e.clientX - startX;
      if (!moved) {
        if (Math.abs(dx) < DRAG_SLOP) return;
        moved = true; dragging = true;
        track.classList.add('is-dragging');
        try { track.setPointerCapture(pointerId); } catch (err) {}
      }
      setPos(clamp(startPos - dx * sign));
      samples.push({ t: e.timeStamp, x: pos() });
      if (samples.length > 6) samples.shift();
    });
    function endDrag(e) {
      if (e.pointerId !== pointerId) return;
      pointerId = null;
      if (!moved) return;
      dragging = false;
      track.classList.remove('is-dragging');
      // glide: carry the release speed a little, then settle on the nearest card
      var v = 0, a = samples[0], b = samples[samples.length - 1];
      if (a && b && b.t > a.t && e.timeStamp - b.t < 80) v = (b.x - a.x) / (b.t - a.t);   // px per ms
      animateTo(nearest(pos() + v * 260), GLIDE_MS, easeOutCubic);
      startTimer();
      // the release must not also open the card under the pointer
      var swallow = function (ev) { ev.preventDefault(); ev.stopPropagation(); };
      track.addEventListener('click', swallow, { capture: true, once: true });
      setTimeout(function () { track.removeEventListener('click', swallow, true); }, 80);
    }
    track.addEventListener('pointerup', endDrag);
    track.addEventListener('pointercancel', endDrag);
    track.addEventListener('dragstart', function (e) { e.preventDefault(); });   // no ghost image of a poster or link

    track.addEventListener('scroll', function () { if (!raf) sync(); }, { passive: true });
    window.addEventListener('resize', sync);
    if (reduce.addEventListener) reduce.addEventListener('change', sync);
    if ('IntersectionObserver' in window) {
      new IntersectionObserver(function (entries) { onScreen = entries[0].isIntersecting; },
                               { threshold: 0.4 }).observe(root);
    }

    root.classList.add('is-ready');
    sync();
    startTimer();
  }

  function boot() { document.querySelectorAll('[data-carousel]').forEach(init); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();

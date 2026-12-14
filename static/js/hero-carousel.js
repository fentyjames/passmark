/* Homepage hero background carousel (templates/index.html, #heroCarousel).
 *
 * Pictures are managed at /admin-tools/hero-images/. Only the first one is in
 * the page's HTML (src); the others carry data-src and are fetched after the
 * page has loaded, unless the visitor is on Data Saver or a 2G link, in which
 * case the hero stays on the first picture.
 *
 * Rotation: crossfade + slow zoom every data-interval seconds (min 3). It
 * stops while the tab is hidden, after the visitor presses Pause, and never
 * starts under prefers-reduced-motion / html[data-motion="reduce"]
 * (WCAG 2.2.2). One picture = no timer.
 */
(function () {
  'use strict';
  var root = document.getElementById('heroCarousel');
  if (!root) return;
  var slides = Array.prototype.slice.call(root.querySelectorAll('.hero-slide'));
  if (slides.length < 2) return;

  var dots = Array.prototype.slice.call(document.querySelectorAll('.hero-carousel-dots span'));
  // One <p> per slide in #heroCaptions (empty = no caption for that picture).
  var captions = Array.prototype.slice.call(document.querySelectorAll('#heroCaptions .hero-caption'));
  var toggle = document.getElementById('heroCarouselToggle');
  var seconds = Math.max(3, parseInt(root.getAttribute('data-interval'), 10) || 6);
  root.style.setProperty('--hero-kb', (seconds * 2) + 's');

  var conn = navigator.connection || {};
  var lowData = !!conn.saveData || /(^|-)2g$/.test(conn.effectiveType || '');
  var reduce = (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) ||
               document.documentElement.getAttribute('data-motion') === 'reduce';

  if (lowData) {
    // Stay on the first picture; no extra downloads, no controls.
    var ctrl = document.querySelector('.hero-carousel-ctrl');
    if (ctrl) ctrl.hidden = true;
    return;
  }

  var current = 0, timer = null, paused = reduce;

  function ready(img) { return !img.getAttribute('data-src') && img.complete && img.naturalWidth > 0; }

  function loadAll() {
    slides.forEach(function (img) {
      var src = img.getAttribute('data-src');
      if (src) { img.src = src; img.removeAttribute('data-src'); }
    });
  }

  function show(i) {
    var next = slides[i];
    if (!ready(next)) return false;          // not downloaded yet: try again next tick
    slides[current].classList.remove('is-active');
    // Restart the zoom on the incoming slide.
    next.classList.remove('is-active'); void next.offsetWidth; next.classList.add('is-active');
    if (dots[current]) dots[current].classList.remove('is-active');
    if (dots[i]) dots[i].classList.add('is-active');
    showCaption(i);
    current = i;
    return true;
  }

  function showCaption(i) {
    captions.forEach(function (c, k) {
      var on = k === i && c.textContent.trim() !== '';
      c.hidden = !on;
      c.classList.toggle('is-active', on);
    });
  }

  function tick() {
    for (var step = 1; step < slides.length; step++) {
      if (show((current + step) % slides.length)) return;
    }
  }

  function start() { if (!timer && !paused && !document.hidden) timer = setInterval(tick, seconds * 1000); }
  function stop() { if (timer) { clearInterval(timer); timer = null; } }

  function setPaused(p) {
    paused = p;
    if (toggle) {
      toggle.setAttribute('aria-pressed', p ? 'true' : 'false');
      toggle.setAttribute('aria-label', toggle.getAttribute(p ? 'data-label-play' : 'data-label-pause'));
      toggle.querySelector('[data-icon="pause"]').hidden = p;
      toggle.querySelector('[data-icon="play"]').hidden = !p;
    }
    if (p) stop(); else start();
  }

  if (toggle) toggle.addEventListener('click', function () { setPaused(!paused); });
  document.addEventListener('visibilitychange', function () { if (document.hidden) stop(); else start(); });

  function begin() {
    loadAll();
    setPaused(paused);
  }
  if (document.readyState === 'complete') begin();
  else window.addEventListener('load', begin, { once: true });
})();

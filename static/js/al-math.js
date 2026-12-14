/* AlMath — maths notation in exam questions, rendered with the self-hosted
 * KaTeX in static/vendor/katex-0.16.11/ (no CDN).
 *
 *   AlMath.watch(rootEl)   render now and again whenever Alpine changes text
 *                          under rootEl (x-text replaces rendered maths, so the
 *                          observer renders it again).
 *   AlMath.render(el)      render once.
 *
 * Only explicit TeX delimiters count: \( … \), \[ … \] and $$ … $$. A single
 * "$" is never maths, so plain-text questions about money ("$5", "Le 20")
 * stay exactly as they were. KaTeX is loaded only when a page actually shows
 * a delimiter, and a formula KaTeX can't parse is left as its source text.
 */
(function () {
  'use strict';
  var BASE = '/static/vendor/katex-0.16.11/';
  var DELIMS = [
    { left: '$$', right: '$$', display: true },
    { left: '\\[', right: '\\]', display: true },
    { left: '\\(', right: '\\)', display: false },
  ];
  var HAS_TEX = /\$\$|\\\(|\\\[/;
  var loading = null;

  function addScript(src) {
    return new Promise(function (ok, fail) {
      var s = document.createElement('script');
      s.src = src; s.defer = true; s.onload = ok; s.onerror = fail;
      document.head.appendChild(s);
    });
  }

  function load() {
    if (window.renderMathInElement) return Promise.resolve();
    if (loading) return loading;
    var css = document.createElement('link');
    css.rel = 'stylesheet'; css.href = BASE + 'katex.min.css';
    document.head.appendChild(css);
    loading = addScript(BASE + 'katex.min.js').then(function () { return addScript(BASE + 'auto-render.min.js'); });
    loading.catch(function () { loading = null; });   // offline and not cached yet: plain text stays
    return loading;
  }

  function render(el) {
    if (!el || !HAS_TEX.test(el.textContent || '')) return Promise.resolve();
    return load().then(function () {
      window.renderMathInElement(el, {
        delimiters: DELIMS, throwOnError: false, strict: 'ignore', trust: false,
        ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code', 'option', 'input', 'select'],
      });
    }).catch(function () {});
  }

  function watch(root) {
    if (!root || root.__alMath) return;
    var busy = false, timer = null;
    var run = function () {
      timer = null;
      if (busy) return;
      busy = true;
      obs.disconnect();
      render(root).then(function () {
        busy = false;
        obs.observe(root, { childList: true, subtree: true, characterData: true });
      });
    };
    var obs = new MutationObserver(function () { if (!timer) timer = setTimeout(run, 60); });
    root.__alMath = obs;
    obs.observe(root, { childList: true, subtree: true, characterData: true });
    run();
  }

  window.AlMath = { render: render, watch: watch, hasTex: function (s) { return HAS_TEX.test(s || ''); } };
})();

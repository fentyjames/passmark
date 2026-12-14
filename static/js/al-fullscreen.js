/**
 * PassMark — hide the browser's URL bar on phones (app-level fullscreen).
 *
 * Modern mobile browsers ignore the old `scrollTo(0, 1)` trick. What does
 * work is the Fullscreen API on the whole document with
 * `navigationUI: 'hide'` (Android Chrome, Samsung Internet, Firefox Android,
 * iPadOS). It needs a user gesture and the browser drops it on every page
 * navigation, so on a phone we re-enter it after the first tap on each page
 * that is not a link click. iPhone Safari has no document fullscreen: there
 * the installed app (Add to Home Screen, manifest `display_override`) is the
 * only way, and al-pwa-install.js already offers it.
 *
 * - Preference per device: localStorage `al-fs` = 'off' disables it. The
 *   avatar menu item [data-al-fs-toggle] switches it.
 * - If the user leaves fullscreen themselves (swipe / back), we stop
 *   re-entering for the rest of the browser session (sessionStorage).
 * - `alFsEl()` = the element-level fullscreen element, ignoring this
 *   app-level one. Viewers (PDF, media, slides, video) use it instead of
 *   `document.fullscreenElement`, which is the <html> element while the app
 *   itself is fullscreen.
 */
(function () {
  'use strict';

  var de = document.documentElement;
  var KEY = 'al-fs';
  var SKIP = 'al-fs-skip';

  function fsEl() {
    return document.fullscreenElement || document.webkitFullscreenElement || null;
  }

  window.alFsEl = function () {
    var el = fsEl();
    return el === de ? null : el;
  };

  function store(session) {
    try { return session ? window.sessionStorage : window.localStorage; } catch (e) { return null; }
  }
  function get(k, session) {
    try { var s = store(session); return s ? s.getItem(k) : null; } catch (e) { return null; }
  }
  function set(k, v, session) {
    try { var s = store(session); if (!s) return; if (v == null) s.removeItem(k); else s.setItem(k, v); } catch (e) {}
  }

  var supported = !!(de.requestFullscreen || de.webkitRequestFullscreen) &&
    !!(document.fullscreenEnabled || document.webkitFullscreenEnabled);

  var phoneMq = window.matchMedia
    ? window.matchMedia('(pointer: coarse) and (max-width: 768px), (pointer: coarse) and (orientation: landscape) and (max-height: 540px)')
    : null;

  function standalone() {
    if (typeof window.isPwaStandalone === 'function') return window.isPwaStandalone();
    return !!(window.matchMedia && (
      window.matchMedia('(display-mode: standalone)').matches ||
      window.matchMedia('(display-mode: fullscreen)').matches)) || window.navigator.standalone === true;
  }

  function eligible() {
    return supported && !!(phoneMq && phoneMq.matches) && !standalone() &&
      !(document.body && document.body.classList.contains('al-embed'));
  }
  function wanted() { return get(KEY) !== 'off'; }
  function active() { return fsEl() === de; }

  function enter() {
    if (fsEl()) return;
    var fn = de.requestFullscreen || de.webkitRequestFullscreen;
    try {
      var p = fn.call(de, { navigationUI: 'hide' });
      if (p && typeof p.catch === 'function') p.catch(function () {});
    } catch (e) {}
  }
  function exit() {
    if (!active()) return;
    var fn = document.exitFullscreen || document.webkitExitFullscreen;
    try {
      var p = fn.call(document);
      if (p && typeof p.catch === 'function') p.catch(function () {});
    } catch (e) {}
  }

  var leaving = false;
  var ours = false;
  var userExit = false;
  window.addEventListener('beforeunload', function () { leaving = true; });
  window.addEventListener('pagehide', function () { leaving = true; });
  window.addEventListener('pageshow', function () { leaving = false; });

  function sync() {
    var on = active();
    de.classList.toggle('al-app-fs', on);
    var btns = document.querySelectorAll('[data-al-fs-toggle]');
    for (var i = 0; i < btns.length; i++) {
      var b = btns[i];
      b.style.display = eligible() ? '' : 'none';
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      var onLbl = b.querySelector('[data-fs-on]');
      var offLbl = b.querySelector('[data-fs-off]');
      if (onLbl) onLbl.hidden = !on;
      if (offLbl) offLbl.hidden = on;
    }
  }

  function onChange() {
    if (active()) {
      ours = true;
    } else if (!fsEl()) {
      // Left by the user's own gesture (not a page change, not our toggle):
      // don't fight them for the rest of this browser session.
      if (ours && !leaving && !userExit) set(SKIP, '1', true);
      ours = false;
      userExit = false;
    }
    sync();
  }
  document.addEventListener('fullscreenchange', onChange);
  document.addEventListener('webkitfullscreenchange', onChange);

  // First tap on the page: enter fullscreen, unless the tap follows a link
  // (the browser would drop fullscreen again on the next page at once) or a
  // control already took the gesture for its own fullscreen (video, slides).
  function onTap(e) {
    if (!eligible() || !wanted() || get(SKIP, true) || fsEl()) return;
    var t = e.target && e.target.closest ? e.target : null;
    if (t && t.closest('[data-al-fs-toggle]')) return;
    var a = t && t.closest('a[href]');
    setTimeout(function () {
      if (leaving || fsEl() || !wanted() || get(SKIP, true)) return;
      if (a && !e.defaultPrevented) {
        var href = a.getAttribute('href') || '';
        if (href.charAt(0) !== '#' && href.indexOf('javascript:') !== 0) return;
      }
      if (t && t.closest('button[type="submit"], input[type="submit"], form button:not([type])') && !e.defaultPrevented) return;
      enter();
    }, 0);
  }
  document.addEventListener('click', onTap);

  // Menu toggle: [data-al-fs-toggle]
  document.addEventListener('click', function (e) {
    var b = e.target && e.target.closest && e.target.closest('[data-al-fs-toggle]');
    if (!b) return;
    e.preventDefault();
    if (active()) {
      userExit = true;
      set(KEY, 'off');
      exit();
    } else {
      set(KEY, null);
      set(SKIP, null, true);
      enter();
    }
  });

  if (phoneMq && phoneMq.addEventListener) phoneMq.addEventListener('change', sync);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', sync);
  else sync();

  window.AlFullscreen = {
    eligible: eligible,
    active: active,
    enter: function () { set(KEY, null); set(SKIP, null, true); enter(); },
    exit: function () { userExit = true; set(KEY, 'off'); exit(); }
  };
})();

/**
 * PassMark Online - Progressive Web App (PWA) Universal Install Controller
 * Handles mobile phones, tablets, and desktop browsers:
 * - Intercepts `beforeinstallprompt` on Chromium/Android/Desktop
 * - Detects iOS Safari and displays native "Add to Home Screen" instructions
 * - Auto-registers /sw.js service worker
 * - Hides install buttons when already running in standalone mode
 */
(function () {
  'use strict';

  // Check if running in standalone/installed mode
  var isStandalone = !!(
    (window.matchMedia && (
      window.matchMedia('(display-mode: standalone)').matches ||
      window.matchMedia('(display-mode: fullscreen)').matches ||
      window.matchMedia('(display-mode: minimal-ui)').matches ||
      window.matchMedia('(display-mode: window-controls-overlay)').matches
    )) ||
    window.navigator.standalone === true ||
    (document.documentElement && document.documentElement.classList.contains('pwa-standalone')) ||
    (document.referrer && document.referrer.includes('android-app://'))
  );

  if (isStandalone && document.documentElement) {
    document.documentElement.classList.add('pwa-standalone');
  }

  window.isPwaStandalone = function () {
    return !!(
      isStandalone ||
      (window.matchMedia && (
        window.matchMedia('(display-mode: standalone)').matches ||
        window.matchMedia('(display-mode: fullscreen)').matches ||
        window.matchMedia('(display-mode: minimal-ui)').matches ||
        window.matchMedia('(display-mode: window-controls-overlay)').matches
      )) ||
      window.navigator.standalone === true ||
      (document.documentElement && document.documentElement.classList.contains('pwa-standalone')) ||
      (document.referrer && document.referrer.includes('android-app://'))
    );
  };

  var isIOS = (
    /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
  ) && !window.MSStream;

  var deferredPrompt = null;

  var AlPwaInstall = {
    isStandalone: isStandalone,
    isIOS: isIOS,
    canInstall: false,
    deferredPrompt: null,

    init: function () {
      if (isStandalone) {
        document.documentElement.classList.add('pwa-standalone');
        this.hideTriggers();
        this.initStandaloneNavigation();
        return;
      }

      // Register service worker if supported and not yet registered
      if ('serviceWorker' in navigator) {
        window.addEventListener('load', function () {
          navigator.serviceWorker.register('/sw.js').catch(function () {});
        });
      }

      // Android / Chromium beforeinstallprompt event
      window.addEventListener('beforeinstallprompt', function (e) {
        e.preventDefault();
        deferredPrompt = e;
        AlPwaInstall.deferredPrompt = e;
        AlPwaInstall.canInstall = true;
        AlPwaInstall.showTriggers();
        window.dispatchEvent(new CustomEvent('al:pwa-can-install', { detail: { isIOS: false } }));
      });

      // iOS devices: can always install via Safari share menu
      if (isIOS && !isStandalone) {
        this.canInstall = true;
        this.showTriggers();
        window.dispatchEvent(new CustomEvent('al:pwa-can-install', { detail: { isIOS: true } }));
      }

      // App installed successfully
      window.addEventListener('appinstalled', function () {
        AlPwaInstall.canInstall = false;
        AlPwaInstall.deferredPrompt = null;
        AlPwaInstall.isStandalone = true;
        document.documentElement.classList.add('pwa-standalone');
        AlPwaInstall.hideTriggers();
        AlPwaInstall.initStandaloneNavigation();
        window.dispatchEvent(new CustomEvent('al:pwa-installed'));
      });

      // Bind click on any trigger elements
      document.addEventListener('click', function (e) {
        var trigger = e.target.closest('[data-pwa-install], .al-pwa-install-trigger');
        if (trigger) {
          e.preventDefault();
          AlPwaInstall.install();
        }
      });
    },

    initStandaloneNavigation: function () {
      if (this._standaloneNavBound) return;
      this._standaloneNavBound = true;

      // In installed PWA (standalone mode), internal navigation should stay
      // within the installed app window rather than launching an external browser window.
      document.addEventListener('click', function (e) {
        if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
          return;
        }
        var anchor = e.target.closest('a');
        if (!anchor || !anchor.href) return;

        var isSameOrigin = false;
        try {
          var url = new URL(anchor.href, window.location.href);
          isSameOrigin = (url.origin === window.location.origin);
        } catch (err) {
          isSameOrigin = false;
        }
        if (!isSameOrigin) return;

        if (anchor.hasAttribute('download') || anchor.hasAttribute('data-pdf-preview')) return;
        var hrefAttr = anchor.getAttribute('href') || '';
        if (hrefAttr.startsWith('#') || hrefAttr.startsWith('javascript:')) return;

        var pathname = url.pathname.toLowerCase();
        var isFileDownload = /\.(pdf|zip|csv|xlsx|docx|pptx)$/i.test(pathname) ||
                             pathname.endsWith('/pdf/') ||
                             url.searchParams.has('export');
        if (isFileDownload) return;

        var targetAttr = (anchor.getAttribute('target') || anchor.target || '').toLowerCase();
        if (targetAttr === '_blank' || isIOS) {
          e.preventDefault();
          window.location.href = anchor.href;
        }
      }, true);
    },

    showTriggers: function () {
      var elements = document.querySelectorAll('[data-pwa-install-card], [data-pwa-install], .al-pwa-install-trigger');
      elements.forEach(function (el) {
        el.removeAttribute('hidden');
        el.style.display = '';
        if (el.classList.contains('hidden')) {
          el.classList.remove('hidden');
        }
      });
    },

    hideTriggers: function () {
      var elements = document.querySelectorAll('[data-pwa-install-card], [data-pwa-install], .al-pwa-install-trigger');
      elements.forEach(function (el) {
        el.style.display = 'none';
      });
    },

    install: function () {
      if (deferredPrompt) {
        deferredPrompt.prompt();
        deferredPrompt.userChoice.then(function (choice) {
          if (choice.outcome === 'accepted') {
            AlPwaInstall.hideTriggers();
          }
          deferredPrompt = null;
          AlPwaInstall.deferredPrompt = null;
        });
      } else if (isIOS) {
        AlPwaInstall.showIOSPrompt();
      } else {
        // No one-tap prompt (Firefox, Samsung Internet before its event, a
        // dismissed prompt...): show the step-by-step guide instead. On
        // /install/ that is the steps on the page; elsewhere, go there.
        var steps = document.getElementById('install-steps');
        if (steps) {
          var mine = steps.querySelector('.is-recommended') || steps;
          mine.scrollIntoView({ behavior: 'smooth', block: 'start' });
          if (mine.focus) mine.focus({ preventScroll: true });
          return;
        }
        window.location.href = '/install/';
      }
    },

    showIOSPrompt: function () {
      var existing = document.getElementById('al-ios-pwa-dialog');
      if (existing) {
        existing.remove();
      }

      var title = (typeof gettext === 'function') ? gettext('Install on iPhone / iPad') : 'Install on iPhone / iPad';
      var step1 = (typeof gettext === 'function')
        ? gettext('Tap the Share button in Safari toolbar below')
        : 'Tap the Share button in Safari toolbar below';
      var step2 = (typeof gettext === 'function')
        ? gettext('Scroll down and tap "Add to Home Screen"')
        : 'Scroll down and tap "Add to Home Screen"';
      var step3 = (typeof gettext === 'function')
        ? gettext('Tap "Add" in the top right corner')
        : 'Tap "Add" in the top right corner';
      var closeText = (typeof gettext === 'function') ? gettext('Got it') : 'Got it';
      // Translations are data, not markup: escape before building innerHTML.
      var esc = function (s) {
        return String(s).replace(/[&<>"']/g, function (ch) {
          return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
        });
      };
      title = esc(title); step1 = esc(step1); step2 = esc(step2); step3 = esc(step3); closeText = esc(closeText);

      var dialog = document.createElement('div');
      dialog.id = 'al-ios-pwa-dialog';
      dialog.className = 'fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm';
      dialog.setAttribute('role', 'dialog');
      dialog.setAttribute('aria-modal', 'true');
      dialog.setAttribute('aria-labelledby', 'al-ios-pwa-title');

      dialog.innerHTML = [
        '<div class="w-full max-w-sm rounded-2xl bg-surface border border-border p-6 shadow-2xl text-center space-y-4" style="background:var(--t-surface);color:var(--t-text);">',
        '  <div class="w-12 h-12 rounded-2xl flex items-center justify-center mx-auto text-white font-bold text-xl" style="background:var(--t-primary);">P</div>',
        '  <h3 id="al-ios-pwa-title" class="text-base font-bold text-text leading-tight">' + title + '</h3>',
        '  <div class="text-start space-y-3 text-xs text-muted2 border-t border-b border-border py-3">',
        '    <div class="flex items-center gap-3">',
        '      <span class="w-6 h-6 rounded-full bg-surf2 flex items-center justify-center font-bold text-primary shrink-0">1</span>',
        '      <span>' + step1 + ' <svg class="inline w-4 h-4 text-sky" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M8.684 13.342C8.886 12.938 9 12.482 9 12c0-.482-.114-.938-.316-1.342m0 2.684a3 3 0 110-2.684m0 2.684l6.632 3.316m-6.632-6l6.632-3.316m0 0a3 3 0 105.367-2.684 3 3 0 00-5.367 2.684zm0 9.316a3 3 0 105.368 2.684 3 3 0 00-5.368-2.684z"/></svg></span>',
        '    </div>',
        '    <div class="flex items-center gap-3">',
        '      <span class="w-6 h-6 rounded-full bg-surf2 flex items-center justify-center font-bold text-primary shrink-0">2</span>',
        '      <span>' + step2 + ' <svg class="inline w-4 h-4 text-emerald-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M12 4v16m8-8H4"/></svg></span>',
        '    </div>',
        '    <div class="flex items-center gap-3">',
        '      <span class="w-6 h-6 rounded-full bg-surf2 flex items-center justify-center font-bold text-primary shrink-0">3</span>',
        '      <span>' + step3 + '</span>',
        '    </div>',
        '  </div>',
        '  <button type="button" class="w-full py-2.5 rounded-xl font-semibold text-sm text-white transition-opacity hover:opacity-90" style="background:var(--t-primary);">' + closeText + '</button>',
        '</div>'
      ].join('');

      dialog.querySelector('button').addEventListener('click', function () {
        dialog.remove();
      });
      dialog.addEventListener('click', function (e) {
        if (e.target === dialog) dialog.remove();
      });

      document.body.appendChild(dialog);
    }
  };

  window.AlPwaInstall = AlPwaInstall;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      AlPwaInstall.init();
    });
  } else {
    AlPwaInstall.init();
  }
})();

/* AlDialog — small, self-hosted alert/confirm dialogs with animated icons
 * (in the spirit of SweetAlert, at a fraction of the weight; styles in
 * static/css/al-dialog.css).
 *
 *   const r = await AlDialog.confirm({ icon: 'warning', title, text,
 *                                      confirmText, cancelText, danger: true });
 *   if (r.isConfirmed) { ... }
 *   AlDialog.success(title, text);   // also .error / .warning / .info
 *   Options also take details: [[label, value], ...], focusCancel, returnFocus.
 *
 * Text is set with textContent only (never HTML). Accessible: role
 * dialog/alertdialog, aria-modal, labelled + described, focus moves in and is
 * trapped, the rest of the page is inert, Esc and the backdrop dismiss, and
 * focus returns to the element that opened it. One dialog at a time; later
 * calls wait their turn.
 */
(function () {
  'use strict';

  var t = function (s) { return (typeof window.gettext === 'function') ? window.gettext(s) : s; };
  var SVG = 'http://www.w3.org/2000/svg';
  var ICONS = {
    success:  [['ring'], ['mark', 'M22 37l10 10 19-21']],
    error:    [['ring'], ['mark', 'M26 26l20 20'], ['mark', 'M46 26L26 46']],
    warning:  [['ring'], ['mark', 'M36 20v20'], ['dot', 36, 50]],
    info:     [['ring'], ['dot', 36, 22], ['mark', 'M36 32v20']],
    question: [['ring'], ['mark', 'M28 28a8 8 0 1 1 11 7.5c-2 1-3 2.5-3 4.5v3'], ['dot', 36, 51]],
    shield:   [['ring'], ['mark', 'M36 18l14 6v10c0 9-6 16-14 19-8-3-14-10-14-19V24z'],
               ['mark', 'M30 36l5 5 9-10']],
  };
  var ALERT_ICONS = { error: 1, warning: 1, question: 1 };
  var seq = 0;
  var queue = Promise.resolve();

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null && text !== '') n.textContent = String(text);
    return n;
  }

  function icon(name) {
    var parts = ICONS[name];
    if (!parts) return null;
    var wrap = el('div', 'al-dlg__icon al-dlg__icon--' + name);
    wrap.setAttribute('aria-hidden', 'true');
    var svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 72 72');
    parts.forEach(function (p) {
      var n;
      if (p[0] === 'ring') {
        n = document.createElementNS(SVG, 'circle');
        n.setAttribute('cx', 36); n.setAttribute('cy', 36); n.setAttribute('r', 32);
        n.setAttribute('pathLength', 201);
      } else if (p[0] === 'dot') {
        n = document.createElementNS(SVG, 'circle');
        n.setAttribute('cx', p[1]); n.setAttribute('cy', p[2]); n.setAttribute('r', 3.2);
      } else {
        n = document.createElementNS(SVG, 'path');
        n.setAttribute('d', p[1]);
        n.setAttribute('pathLength', 80);
      }
      n.setAttribute('class', p[0]);
      svg.appendChild(n);
    });
    wrap.appendChild(svg);
    return wrap;
  }

  function focusables(root) {
    return Array.prototype.filter.call(
      root.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'),
      function (n) { return !n.disabled && n.offsetParent !== null; });
  }

  function topModal() {
    var open;
    try { open = document.querySelectorAll('dialog:modal'); }
    catch (e) { open = document.querySelectorAll('dialog[open]'); }
    return open.length ? open[open.length - 1] : null;
  }

  function reducedMotion() {
    return document.documentElement.getAttribute('data-motion') === 'reduce' ||
      (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  function open(o) {
    return new Promise(function (resolve) {
      var id = 'al-dlg-' + (++seq);
      // returnFocus: where focus goes on close, for callers whose trigger lost
      // focus before the dialog opened (e.g. it was disabled during a request).
      var opener = o.returnFocus || document.activeElement;
      var root = el('div', 'al-dlg' + (o.danger ? ' al-dlg--danger' : ''));
      var backdrop = el('div', 'al-dlg__backdrop');
      var panel = el('div', 'al-dlg__panel');
      panel.setAttribute('role', o.role || (ALERT_ICONS[o.icon] || o.danger ? 'alertdialog' : 'dialog'));
      panel.setAttribute('aria-modal', 'true');
      panel.setAttribute('tabindex', '-1');

      var ic = icon(o.icon);
      if (ic) panel.appendChild(ic);
      var title = el('h2', 'al-dlg__title', o.title);
      title.id = id + '-title';
      panel.appendChild(title);
      panel.setAttribute('aria-labelledby', title.id);
      if (o.text) {
        var text = el('p', 'al-dlg__text', o.text);
        text.id = id + '-text';
        panel.appendChild(text);
        panel.setAttribute('aria-describedby', text.id);
      }
      if (o.details && o.details.length) {
        var dl = el('dl', 'al-dlg__details');
        o.details.forEach(function (row) {
          dl.appendChild(el('dt', '', row[0]));
          dl.appendChild(el('dd', '', row[1]));
        });
        panel.appendChild(dl);
      }

      var actions = el('div', 'al-dlg__actions');
      var cancel = null;
      if (o.showCancel) {
        cancel = el('button', 'al-btn al-btn-secondary', o.cancelText || t('Cancel'));
        cancel.type = 'button';
        actions.appendChild(cancel);
      }
      var confirm = el('button', 'al-btn ' + (o.danger ? 'al-btn-danger' : 'al-btn-primary'),
                       o.confirmText || t('OK'));
      confirm.type = 'button';
      actions.appendChild(confirm);
      panel.appendChild(actions);

      root.appendChild(backdrop);
      root.appendChild(panel);

      // A native <dialog> opened with showModal() sits in the top layer, above
      // anything in <body>; mount inside the topmost one so this shows over it.
      var host = topModal() || document.body;
      // Everything else becomes inert while the dialog is open.
      var made_inert = [];
      Array.prototype.forEach.call(host.children, function (n) {
        if (!n.hasAttribute('inert')) { n.setAttribute('inert', ''); made_inert.push(n); }
      });
      var prevOverflow = document.documentElement.style.overflow;
      document.documentElement.style.overflow = 'hidden';
      host.appendChild(root);

      var done = false;
      function close(result) {
        if (done) return;
        done = true;
        document.removeEventListener('keydown', onKey, true);
        var finish = function () {
          root.remove();
          made_inert.forEach(function (n) { n.removeAttribute('inert'); });
          document.documentElement.style.overflow = prevOverflow;
          if (opener && typeof opener.focus === 'function' && document.contains(opener)) {
            try { opener.focus({ preventScroll: true }); } catch (e) { opener.focus(); }
          }
          resolve(result);
        };
        if (reducedMotion()) return finish();
        root.setAttribute('data-closing', '');
        setTimeout(finish, 180);
      }
      function dismiss(reason) {
        close({ isConfirmed: false, isDismissed: true, dismiss: reason });
      }
      function onKey(e) {
        if (e.key === 'Escape') {
          // Stop it here so a modal underneath (Alpine @keydown.escape.window
          // or a native <dialog>) doesn't close and lose its form too.
          e.preventDefault(); e.stopPropagation();
          if (o.allowEscape !== false) dismiss('esc');
          return;
        }
        if (e.key === 'Tab') {
          var f = focusables(panel);
          if (!f.length) { e.preventDefault(); panel.focus(); return; }
          var first = f[0], last = f[f.length - 1];
          if (e.shiftKey && (document.activeElement === first || document.activeElement === panel)) {
            e.preventDefault(); last.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault(); first.focus();
          }
        }
      }
      document.addEventListener('keydown', onKey, true);
      confirm.addEventListener('click', function () {
        close({ isConfirmed: true, isDismissed: false });
      });
      if (cancel) cancel.addEventListener('click', function () { dismiss('cancel'); });
      backdrop.addEventListener('click', function () {
        if (o.allowOutsideClick !== false) dismiss('backdrop');
      });

      // Destructive confirms start on Cancel so Enter can't trigger them by accident.
      ((o.danger && cancel) || o.focusCancel ? cancel : confirm).focus();
    });
  }

  function fire(o) {
    var run = queue.then(function () { return open(o || {}); });
    queue = run.catch(function () {});
    return run;
  }

  function shorthand(iconName) {
    return function (title, text, extra) {
      var o = { icon: iconName, title: title, text: text };
      if (extra) for (var k in extra) o[k] = extra[k];
      return fire(o);
    };
  }

  function humanize(key) {
    var s = String(key).replace(/_/g, ' ').trim();
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  /* A failed API call as a friendly error dialog:
   *   AlDialog.apiError(body)                    // body = the parsed JSON error, or null
   *   AlDialog.apiError(body, { title, labels: {field: 'Shown label'}, returnFocus })
   * Uses the server's readable `detail` and lists up to six `field_errors`.
   * With no body (the request never got an answer) it explains being offline
   * or unreachable. Never shows a raw "ErrorDetail(...)" string. */
  function apiError(data, o) {
    o = o || {};
    data = (data && typeof data === 'object') ? data : null;
    // The person pressed Cancel in the upload tray (al-upload.js): they know.
    if (data && data.error_type === 'upload_cancelled') return Promise.resolve({ isConfirmed: false, isDismissed: true });
    if (!data) {
      var offline = typeof navigator !== 'undefined' && navigator.onLine === false;
      return fire({ icon: 'warning', returnFocus: o.returnFocus,
        title: o.title || (offline ? t("You're offline") : t("Couldn't reach the server")),
        text: t('Check your connection and try again. Nothing was saved.') });
    }
    var fe = (data.field_errors && typeof data.field_errors === 'object') ? data.field_errors : null;
    if (!fe) {
      // Views that return `serializer.errors` themselves skip the shared
      // handler: {"email": ["..."]}. Read that shape too.
      fe = {};
      Object.keys(data).forEach(function (k) {
        if (k !== 'detail' && k !== 'status_code' && k !== 'error_type' && k !== 'code') fe[k] = data[k];
      });
    }
    var labels = o.labels || {};
    var details = [], general = '';
    Object.keys(fe).forEach(function (k) {
      var v = fe[k];
      var msg = Array.isArray(v) ? v[0] : v;
      if (typeof msg !== 'string' || !msg) return;
      if (k === 'non_field_errors' || k === 'detail') { general = general || msg; return; }
      if (details.length < 6) details.push([labels[k] || humanize(k), msg]);
    });
    var detail = (typeof data.detail === 'string' && data.detail.indexOf('ErrorDetail(') < 0) ? data.detail : '';
    var text = general || (details.length ? t('Please correct the details below and try again.') : '')
      || detail || o.fallback || t('Something went wrong. Please try again.');
    return fire({ icon: 'error', title: o.title || t("Couldn't save"), text: text,
                  details: details.length ? details : undefined, returnFocus: o.returnFocus });
  }

  window.AlDialog = {
    fire: fire,
    apiError: apiError,
    confirm: function (o) {
      var c = { icon: 'question', showCancel: true };
      for (var k in o) c[k] = o[k];
      return fire(c);
    },
    success: shorthand('success'),
    error: shorthand('error'),
    warning: shorthand('warning'),
    info: shorthand('info'),
  };
})();

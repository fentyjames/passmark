/* AlUpload — every file upload in the app, with progress (static/css/al-upload.css).
 *
 * fetch() can't report upload progress, so a request whose body is FormData
 * holding a File/Blob goes through XMLHttpRequest instead. Auth.apiFetch
 * (base.html) routes such requests here automatically, so every existing and
 * future upload gets this for free:
 *
 *   * the upload tray: one row per upload with file name, bytes sent, speed,
 *     time left and an animated bar; then "Processing…" (indeterminate) while
 *     the server scans/reads the file; a drawn tick on success, red on failure.
 *     Rows appear only if the upload is still running after SHOW_AFTER_MS, so
 *     instant uploads don't flash.
 *   * Cancel: aborts the request. The caller gets a normal Response (status 499,
 *     error_type "upload_cancelled") so its usual error path runs;
 *     AlDialog.apiError stays quiet for that code.
 *
 * AlUpload.send(url, body, opts) -> Promise<Response>, rejecting with a TypeError
 * on a network failure, exactly like fetch(), so apiFetchQueued's offline queue
 * still works. opts: { method, headers, onProgress(pct, loaded, total),
 * label, tray: false (no tray row), auth: false (no refresh-and-retry on 401) }.
 * A 401 refreshes the sign-in cookies once (Auth.refresh) and re-sends, as apiFetch does.
 *
 * Accessible: the tray is a labelled region; each row has a progressbar with
 * aria-valuetext; start / finish / failure are announced politely (not every
 * percent). Motion is dropped under reduced motion (CSS).
 */
(function () {
  'use strict';
  var SHOW_AFTER_MS = 250;
  var DONE_LINGER_MS = 2600;
  var FAIL_LINGER_MS = 9000;
  var seq = 0;
  var tray = null, list = null, live = null;

  // Auth and AlNet are top-level consts in base.html (not window properties):
  // reach them by name, guarded, at call time.
  function auth() { return (typeof Auth !== 'undefined') ? Auth : null; }
  function net(d) { try { if (typeof AlNet !== 'undefined') AlNet.bump(d); } catch (e) {} }

  function t(s) { return (typeof window.gettext === 'function') ? window.gettext(s) : s; }
  function fmt(s, args) { return (typeof window.interpolate === 'function') ? window.interpolate(s, args) : s.replace(/%s/g, function () { return args.shift(); }); }

  function bytes(n) {
    if (!isFinite(n) || n < 0) return '';
    if (n < 1024) return n + ' B';
    if (n < 1048576) return Math.round(n / 1024) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(n < 10485760 ? 1 : 0) + ' MB';
    return (n / 1073741824).toFixed(1) + ' GB';
  }
  function duration(sec) {
    sec = Math.max(1, Math.round(sec));
    if (sec < 60) return fmt(t('%s s left'), [sec]);
    var m = Math.floor(sec / 60), s = sec % 60;
    if (m < 60) return fmt(t('%s min %s s left'), [m, s]);
    return fmt(t('%s h %s min left'), [Math.floor(m / 60), m % 60]);
  }

  function filesIn(body) {
    var out = [];
    if (typeof FormData === 'undefined' || !(body instanceof FormData)) return out;
    try {
      body.forEach(function (v) { if (typeof Blob !== 'undefined' && v instanceof Blob && v.size > 0) out.push(v); });
    } catch (e) { /* very old browsers */ }
    return out;
  }
  function hasFile(body) { return filesIn(body).length > 0; }

  function labelFor(body, given) {
    if (given) return given;
    var files = filesIn(body);
    if (!files.length) return t('Uploading');
    var first = files[0].name || t('File');
    return files.length > 1 ? fmt(t('%s and %s more'), [first, files.length - 1]) : first;
  }
  function kindOf(name) {
    var ext = String(name || '').toLowerCase().split('.').pop();
    if (/^(png|jpe?g|gif|webp|svg|heic|bmp)$/.test(ext)) return 'image';
    if (/^(mp4|webm|mov|mkv|avi|m4v)$/.test(ext)) return 'video';
    if (/^(mp3|wav|ogg|m4a|aac|opus|weba)$/.test(ext)) return 'audio';
    if (ext === 'pdf') return 'pdf';
    return 'doc';
  }

  // ── Tray DOM ──────────────────────────────────────────────────────
  var ICONS = {
    doc: '<path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z"/><path d="M14 3v5h5"/>',
    pdf: '<path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M21 17l-5-5-9 8"/>',
    video: '<rect x="3" y="5" width="13" height="14" rx="2"/><path d="M16 10l5-3v10l-5-3z"/>',
    audio: '<path d="M9 18V6l11-2v12"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
  };
  function svg(inner, cls) {
    return '<svg class="' + cls + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
           'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + inner + '</svg>';
  }

  function ensureTray() {
    if (tray && document.body.contains(tray)) return;
    tray = document.createElement('section');
    tray.className = 'al-up-tray';
    tray.setAttribute('aria-label', t('Uploads'));
    list = document.createElement('ul');
    list.className = 'al-up-list';
    live = document.createElement('p');
    live.className = 'al-up-sr';
    live.setAttribute('aria-live', 'polite');
    tray.appendChild(list);
    tray.appendChild(live);
    document.body.appendChild(tray);
  }
  function announce(msg) {
    if (!live) return;
    live.textContent = '';
    setTimeout(function () { live.textContent = msg; }, 30);
  }

  function Row(label, total, onCancel) {
    this.id = 'al-up-' + (++seq);
    this.label = label;
    this.total = total;
    this.onCancel = onCancel;
    this.el = null;
    this.shown = false;
    this.state = 'uploading';
    this.loaded = 0;
    this.started = Date.now();
    this.rate = 0;           // bytes/s, smoothed
    this._lastT = this.started;
    this._lastLoaded = 0;
  }
  Row.prototype.mount = function () {
    if (this.shown) return;
    ensureTray();
    var li = document.createElement('li');
    li.className = 'al-up-row';
    li.dataset.state = this.state;
    li.innerHTML =
      '<span class="al-up-icon">' + svg(ICONS[kindOf(this.label)] || ICONS.doc, 'al-up-glyph') +
        svg('<circle class="al-up-check-ring" cx="12" cy="12" r="9"/><path class="al-up-check-mark" d="M8 12.5l2.6 2.6L16 9.8"/>', 'al-up-done') +
        svg('<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5h.01"/>', 'al-up-fail') +
      '</span>' +
      '<div class="al-up-body">' +
        '<p class="al-up-name"></p>' +
        '<div class="al-up-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100"><span class="al-up-fill"></span></div>' +
        '<p class="al-up-meta"></p>' +
      '</div>' +
      '<button type="button" class="al-up-x">' + svg('<path d="M6 6l12 12M18 6L6 18"/>', '') + '</button>';
    li.querySelector('.al-up-name').textContent = this.label;
    li.querySelector('.al-up-name').title = this.label;
    li.querySelector('.al-up-bar').setAttribute('aria-label', fmt(t('Uploading %s'), [this.label]));
    var self = this;
    li.querySelector('.al-up-x').addEventListener('click', function () {
      if (self.state === 'uploading' || self.state === 'processing') { if (self.onCancel) self.onCancel(); }
      else self.remove();
    });
    this.el = li;
    list.appendChild(li);
    this.shown = true;
    announce(fmt(t('Uploading %s'), [this.label]));
    this.render();
  };
  Row.prototype.progress = function (loaded, total) {
    if (total) this.total = total;
    var now = Date.now(), dt = (now - this._lastT) / 1000;
    if (dt >= 0.25) {
      var inst = (loaded - this._lastLoaded) / dt;
      this.rate = this.rate ? this.rate * 0.7 + inst * 0.3 : inst;
      this._lastT = now; this._lastLoaded = loaded;
    }
    this.loaded = loaded;
    if (this.total && loaded >= this.total && this.state === 'uploading') this.state = 'processing';
    this.render();
  };
  Row.prototype.pct = function () {
    return this.total ? Math.min(100, Math.round(this.loaded * 100 / this.total)) : 0;
  };
  Row.prototype.render = function () {
    if (!this.el) return;
    var li = this.el, pct = this.pct();
    li.dataset.state = this.state;
    var bar = li.querySelector('.al-up-bar'), fill = li.querySelector('.al-up-fill');
    var meta = li.querySelector('.al-up-meta'), x = li.querySelector('.al-up-x');
    var text;
    if (this.state === 'uploading') {
      fill.style.transform = 'scaleX(' + (pct / 100) + ')';
      bar.setAttribute('aria-valuenow', String(pct));
      text = this.total ? fmt(t('%s of %s'), [bytes(this.loaded), bytes(this.total)]) + ' · ' + pct + '%' : t('Uploading…');
      if (this.rate > 0 && this.total && this.loaded > 0 && Date.now() - this.started > 1200) {
        text += ' · ' + bytes(this.rate) + '/s · ' + duration((this.total - this.loaded) / this.rate);
      }
      bar.setAttribute('aria-valuetext', pct + '%');
      x.setAttribute('aria-label', fmt(t('Cancel upload of %s'), [this.label]));
    } else if (this.state === 'processing') {
      fill.style.transform = '';
      bar.removeAttribute('aria-valuenow');
      text = t('Uploaded. Processing on the server…');
      bar.setAttribute('aria-valuetext', text);
      x.setAttribute('aria-label', fmt(t('Cancel upload of %s'), [this.label]));
    } else if (this.state === 'done') {
      fill.style.transform = 'scaleX(1)';
      bar.setAttribute('aria-valuenow', '100');
      text = this.total ? fmt(t('Done · %s'), [bytes(this.total)]) : t('Done');
      bar.setAttribute('aria-valuetext', text);
      x.setAttribute('aria-label', fmt(t('Dismiss %s'), [this.label]));
    } else {
      // failed / cancelled: keep the bar at how far the bytes got
      fill.style.transform = 'scaleX(' + (this.total ? Math.min(1, this.loaded / this.total) : 1) + ')';
      text = this.message || t('Upload failed');
      bar.setAttribute('aria-valuetext', text);
      x.setAttribute('aria-label', fmt(t('Dismiss %s'), [this.label]));
    }
    meta.textContent = text;
  };
  Row.prototype.finish = function (state, message) {
    this.state = state;
    this.message = message || '';
    if (!this.shown) return;
    this.render();
    if (state === 'done') announce(fmt(t('%s uploaded'), [this.label]));
    else if (state === 'cancelled') announce(fmt(t('Upload of %s cancelled'), [this.label]));
    else announce(fmt(t('Upload of %s failed'), [this.label]));
    var self = this;
    setTimeout(function () { self.remove(); }, state === 'done' || state === 'cancelled' ? DONE_LINGER_MS : FAIL_LINGER_MS);
  };
  Row.prototype.remove = function () {
    var li = this.el;
    if (!li || li.dataset.leaving) return;
    li.dataset.leaving = '1';
    var gone = function () { if (li.parentNode) li.parentNode.removeChild(li); };
    li.addEventListener('animationend', gone, { once: true });
    setTimeout(gone, 400);  // reduced motion: no animationend
  };

  // ── Response from an XHR ──────────────────────────────────────────
  function headersOf(xhr) {
    var h = new Headers();
    (xhr.getAllResponseHeaders() || '').trim().split(/[\r\n]+/).forEach(function (line) {
      var i = line.indexOf(':');
      if (i > 0) { try { h.append(line.slice(0, i).trim(), line.slice(i + 1).trim()); } catch (e) {} }
    });
    return h;
  }
  function toResponse(xhr) {
    var status = xhr.status;
    var nullBody = status === 204 || status === 205 || status === 304;
    return new Response(nullBody ? null : xhr.response, { status: status, statusText: xhr.statusText, headers: headersOf(xhr) });
  }
  function cancelledResponse() {
    return new Response(JSON.stringify({ detail: t('Upload cancelled.'), error_type: 'upload_cancelled', status_code: 499 }),
                        { status: 499, headers: { 'Content-Type': 'application/json' } });
  }

  function xhrOnce(url, body, o, row) {
    return new Promise(function (resolve, reject) {
      var xhr = new XMLHttpRequest();
      xhr.open(o.method || 'POST', url, true);
      xhr.responseType = 'blob';
      var headers = o.headers || {};
      Object.keys(headers).forEach(function (k) {
        if (k.toLowerCase() !== 'content-type') xhr.setRequestHeader(k, headers[k]);  // multipart boundary: browser
      });
      // Signed in by the HttpOnly sign-in cookies (same-origin XHR sends them);
      // the CSRF header is what lets a cookie-authenticated upload through.
      if (!Object.keys(headers).some(function (k) { return k.toLowerCase() === 'x-csrftoken'; })) {
        var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        if (m) xhr.setRequestHeader('X-CSRFToken', decodeURIComponent(m[1]));
      }
      xhr.upload.onprogress = function (e) {
        if (row) row.progress(e.loaded, e.lengthComputable ? e.total : 0);
        if (o.onProgress) {
          try { o.onProgress(e.lengthComputable ? Math.round(e.loaded * 100 / e.total) : null, e.loaded, e.total); } catch (err) {}
        }
      };
      xhr.upload.onload = function () { if (row) row.progress(row.total || row.loaded, row.total); };
      xhr.onload = function () { resolve(xhr); };
      xhr.onerror = function () { reject(new TypeError('Failed to fetch')); };
      xhr.ontimeout = function () { reject(new TypeError('Failed to fetch')); };
      xhr.onabort = function () { resolve(null); };
      if (row) row.abort = function () { xhr.abort(); };
      xhr.send(body);
    });
  }

  async function send(url, body, opts) {
    var o = opts || {};
    var total = filesIn(body).reduce(function (s, f) { return s + f.size; }, 0);
    var cancelled = false;
    var row = o.tray === false ? null : new Row(labelFor(body, o.label), total, function () {
      cancelled = true; if (row.abort) row.abort();
    });
    var timer = row ? setTimeout(function () { row.mount(); }, SHOW_AFTER_MS) : null;
    net(1);
    try {
      var xhr = await xhrOnce(url, body, o, row);
      var a = auth();
      if (xhr && xhr.status === 401 && o.auth !== false && a) {
        await a.refresh();   // new cookies; a failed refresh may mean another tab already did it
        if (row) { row.loaded = 0; row._lastLoaded = 0; row.state = 'uploading'; row.render(); }
        xhr = await xhrOnce(url, body, o, row);
        if (xhr && xhr.status === 401) { a.clear(); window.location.href = '/login/'; if (row) row.finish('failed'); return null; }
      }
      if (!xhr || cancelled) {
        if (row) row.finish('cancelled', t('Cancelled'));
        return cancelledResponse();
      }
      var res = toResponse(xhr);
      if (res.status === 503 && res.headers.get('X-AI-Disabled') && window.alAiOff) window.alAiOff();
      if (row) {
        if (res.ok) row.finish('done');
        else {
          var msg = '';
          try { var d = await res.clone().json(); msg = d && typeof d.detail === 'string' ? d.detail : ''; } catch (e) {}
          row.finish('failed', msg || t('Upload failed'));
        }
      }
      return res;
    } catch (err) {
      if (row) row.finish('failed', navigator.onLine === false ? t("You're offline") : t("Couldn't reach the server"));
      throw err;
    } finally {
      if (timer && row && !row.shown) clearTimeout(timer);  // finished before it was worth showing
      net(-1);
    }
  }

  window.AlUpload = { send: send, hasFile: hasFile, bytes: bytes };
})();

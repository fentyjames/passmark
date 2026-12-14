/* Printable PIN sign-in cards for a class.
 *   AlClassCards.print(classInfo, children)
 *   classInfo: {className, schoolName}   children: [{first_name, last_name, username, pin}]
 * Builds a standalone A4 document (8 cards per page, black and white) and prints it
 * from a hidden iframe, never by printing the app shell itself. PINs are only used
 * to build the document; nothing is stored. Every value is escaped. */
(function () {
  'use strict';
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function g(s) { return (typeof gettext === 'function') ? gettext(s) : s; }

  // Logo URLs from the page's {% print_brand as_template=True %} block:
  // [PassMark logo, institution logo] ('' when absent).
  function logos() {
    var t = document.getElementById('al-print-brand');
    var imgs = t && t.content ? t.content.querySelectorAll('img') : [];
    return [imgs[0] ? imgs[0].getAttribute('src') : '', imgs[1] ? imgs[1].getAttribute('src') : ''];
  }
  function logo(src, alt) {
    return src ? '<img class="lg" src="' + esc(src) + '" alt="' + esc(alt) + '">' : '<span class="lg"></span>';
  }

  function build(info, children) {
    var origin = window.location.origin + '/login/';
    var lg = logos();
    var brand = '<div class="brand">' + logo(lg[0], 'PassMark Online') +
      '<div class="school">' + esc(info.schoolName) + '</div>' + logo(lg[1], info.schoolName || '') + '</div>';
    var cards = children.map(function (c) {
      var name = ((c.first_name || '') + ' ' + (c.last_name || '')).trim();
      return '<div class="card">' + brand +
        '<div class="name">' + esc(name) + '</div>' +
        '<div class="cls">' + esc(info.className) + '</div>' +
        '<div class="row"><span>' + esc(g('Username')) + '</span><b>' + esc(c.username) + '</b></div>' +
        '<div class="row"><span>' + esc(g('PIN')) + '</span><b class="pin">' + esc(c.pin) + '</b></div>' +
        '<div class="row"><span>' + esc(g('Sign in at')) + '</span><b class="url">' + esc(origin) + '</b></div>' +
        '<div class="safe">' + esc(g('Keep this card safe')) + '</div>' +
        '</div>';
    }).join('');
    var title = g('Class cards') + ' - ' + (info.className || '');
    return '<!doctype html><html lang="' + esc(document.documentElement.lang || 'en') +
      '" dir="' + esc(document.documentElement.dir || 'ltr') + '"><head><meta charset="utf-8"><title>' +
      esc(title) + '</title><style>' +
      '@page{size:A4;margin:10mm}' +
      'body{margin:0;font:11pt/1.35 Arial,Helvetica,sans-serif;color:#000;background:#fff}' +
      '.sheet{display:grid;grid-template-columns:1fr 1fr;grid-auto-rows:66mm;gap:4mm}' +
      '.card{border:1.5px dashed #000;padding:4mm 5mm;box-sizing:border-box;break-inside:avoid;overflow:hidden}' +
      '.brand{display:flex;align-items:center;gap:2mm}.lg{height:8mm;width:16mm;object-fit:contain}' +
      '.brand .lg:last-child{object-position:right center}' +
      '.school{flex:1;text-align:center;font-size:9pt;text-transform:uppercase;letter-spacing:.04em}' +
      '.name{font-size:15pt;font-weight:700;margin-top:1mm}.cls{font-size:10pt;margin-bottom:2mm}' +
      '.row{display:flex;justify-content:space-between;gap:4mm;border-top:1px solid #000;padding:1mm 0;font-size:10pt}' +
      '.pin{font:700 17pt "Courier New",monospace;letter-spacing:.2em}.url{font-size:8.5pt;word-break:break-all}' +
      '.safe{margin-top:1.5mm;font-size:8.5pt;font-style:italic}' +
      '</style></head><body><div class="sheet">' + cards + '</div></body></html>';
  }

  var FRAME_ID = 'al-class-cards-frame';
  // Drop the print frame (and the PIN document in it) from the page.
  function clear() {
    var f = document.getElementById(FRAME_ID);
    if (f) f.remove();
  }

  function print(info, children) {
    if (!children || !children.length) return;
    var doc = build(info || {}, children);
    clear();
    var frame = document.createElement('iframe');
    frame.id = FRAME_ID;
    frame.setAttribute('aria-hidden', 'true');
    frame.style.cssText = 'position:fixed;inset-inline-end:0;bottom:0;width:0;height:0;border:0;visibility:hidden;';
    document.body.appendChild(frame);
    var w = frame.contentWindow;
    w.document.open(); w.document.write(doc); w.document.close();
    var cleanup = function () { setTimeout(function () { if (frame.parentNode) frame.remove(); }, 500); };
    w.addEventListener('afterprint', cleanup);
    // Wait for the logos (at most 3 s) so they are on the printed cards.
    var pending = Array.prototype.filter.call(w.document.images, function (i) { return !i.complete; });
    var left = pending.length, done = false;
    var go = function () {
      if (done) return;
      done = true;
      w.focus(); w.print(); setTimeout(cleanup, 60000);
    };
    if (!left) { setTimeout(go, 50); return; }
    pending.forEach(function (i) { i.onload = i.onerror = function () { if (--left <= 0) go(); }; });
    setTimeout(go, 3000);
  }

  window.AlClassCards = { print: print, clear: clear, _build: build };
})();

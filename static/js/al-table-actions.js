/* Three-dot row menus (.al-acts). Markup and styles: static/css/al-table-actions.css.
 *
 * One delegated set of listeners serves every table, including rows Alpine
 * renders later. The menu stays inside its row, so its items keep the row's
 * Alpine scope; the popover API lifts it above scroll containers.
 */
(function () {
  'use strict';
  if (!('popover' in HTMLElement.prototype)) return;   // the CSS lists the items instead

  var btn = null, menu = null, at = null;   // at: where btn was when the menu opened

  function items() {
    return Array.prototype.filter.call(menu.querySelectorAll('.al-acts__item'), function (i) {
      return !i.disabled && i.offsetParent !== null;
    });
  }

  function place() {
    var r = at = btn.getBoundingClientRect(), w = menu.offsetWidth, h = menu.offsetHeight, gap = 6, edge = 8;
    var x = document.documentElement.dir === 'rtl' ? r.left : r.right - w;
    var y = r.bottom + gap;
    if (y + h > window.innerHeight - edge) y = r.top - gap - h;
    menu.style.left = Math.max(edge, Math.min(x, window.innerWidth - w - edge)) + 'px';
    menu.style.top = Math.max(edge, Math.min(y, window.innerHeight - h - edge)) + 'px';
  }

  function close(refocus) {
    if (!menu) return;
    var b = btn, m = menu;
    btn = menu = null;
    b.setAttribute('aria-expanded', 'false');
    if (refocus) b.focus({ preventScroll: true });
    if (m.matches(':popover-open')) m.hidePopover();
  }

  function open(b) {
    close();
    var m = b.parentElement.querySelector('.al-acts__menu');
    if (!m) return;
    btn = b; menu = m;
    m.setAttribute('role', 'menu');
    m.setAttribute('aria-label', b.getAttribute('aria-label') || '');
    m.showPopover();
    m.querySelectorAll('.al-acts__item').forEach(function (i) {
      i.setAttribute('role', 'menuitem');
      i.tabIndex = -1;
      // Dialogs hand focus back to the control that opened them. A menu item is
      // hidden by then, so send that focus to the row's three-dot button.
      i.focus = function (o) {
        HTMLElement.prototype.focus.call(m.matches(':popover-open') ? i : b, o);
      };
    });
    b.setAttribute('aria-expanded', 'true');
    place();
    var first = items()[0];
    if (first) first.focus({ preventScroll: true });
  }

  // Capture phase: the menu is closed, with focus on its button, before the
  // item's own handler runs and perhaps opens a dialog.
  document.addEventListener('click', function (e) {
    var t = e.target.closest ? e.target : null;
    var b = t && t.closest('.al-acts__more');
    if (b) { if (b === btn) close(true); else open(b); return; }
    if (!menu) return;
    if (!menu.contains(e.target)) close();
    else if (t && t.closest('.al-acts__item')) close(true);
  }, true);

  document.addEventListener('keydown', function (e) {
    if (!menu) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true); return; }
    if (e.key === 'Tab') { close(true); return; }
    var list = items(), i = list.indexOf(document.activeElement), n = list.length, to;
    if (!n) return;
    if (e.key === 'ArrowDown') to = (i + 1) % n;
    else if (e.key === 'ArrowUp') to = (i - 1 + n) % n;
    else if (e.key === 'Home') to = 0;
    else if (e.key === 'End') to = n - 1;
    else return;
    e.preventDefault();
    list[to].focus();
  }, true);

  // The menu is fixed to the viewport: close it when its row moves. Compare
  // positions, because a late scroll event (momentum, the phone's address bar)
  // can arrive just after opening without the row having moved.
  function moved(e) {
    if (!menu || (e.target.nodeType && menu.contains(e.target))) return;
    var r = btn.getBoundingClientRect();
    if (Math.abs(r.top - at.top) > 4 || Math.abs(r.right - at.right) > 4) close();
  }
  document.addEventListener('scroll', moved, true);
  window.addEventListener('resize', moved);
})();

/* PassMark — Library reading + offline-save wiring.
   Progressive enhancement: with JS off the page's <a … download> links work. */
(function () {
  'use strict';

  function token() {
    return (typeof Auth !== 'undefined' && Auth.getToken && Auth.getToken()) || '';
  }

  function openResource(el) {
    var url = el.getAttribute('data-url');
    var dl = el.getAttribute('data-download') || url;
    var kind = (el.getAttribute('data-kind') || '').toLowerCase();
    var title = el.getAttribute('data-title') || '';
    if (!url) return;
    if (kind === 'pdf' && window.AlPdf) {
      AlPdf.open(url, title, { download: dl });
      return;
    }
    var mediaKind = kind === 'mp4' ? 'video'
      : kind === 'mp3' ? 'audio'
      : kind === 'image' ? 'image'
      : (kind === 'doc' || kind === 'docx') ? 'doc'
      : '';
    if (mediaKind && window.AlMedia) {
      AlMedia.open(url, title, { kind: mediaKind, download: dl });
      return;
    }
    window.location.href = dl;            // last-resort
  }

  // Library file URLs are TimestampSigner-signed (apps/library/models.py
  // signed_view_url / signed_download_url): every server render — and every
  // access?ttl=offline call — mints a fresh ?t=<token>, so the full URL
  // string is never stable across page loads even though the underlying
  // resource is. The stable identity is the path in front of the query
  // string (reverse('library-item-file', args=[pk]), i.e. /library/<pk>/file/).
  // Cache Storage keys on the exact request URL with no built-in
  // stable-identity convention (unlike lessons/player.js, which caches
  // already-stable unsigned media URLs) — so match/delete by path with
  // {ignoreSearch: true} against that cache directly, rather than the
  // exact-string AlOffline.cacheMedia/deleteMedia helpers, and resolve back
  // to whichever *actual* token-bearing URL is on record in the cache.
  function stableKey(url) {
    var i = url.indexOf('?');
    return i === -1 ? url : url.slice(0, i);
  }

  // Returns the exact URL string this resource is cached under (so callers
  // can hand it straight to AlOffline.deleteMedia later), or null.
  async function findCached(url) {
    try {
      if (!window.AlOffline || !('caches' in window)) return null;
      var cache = await caches.open(AlOffline.MEDIA_CACHE);
      var matches = await cache.keys(stableKey(url), { ignoreSearch: true });
      return matches.length ? matches[0].url : null;
    } catch (e) { return null; }
  }

  // The offline button rewrites its own data-url to the cached copy's key, but
  // the sibling "Read here" button was rendered with its own freshly-signed
  // URL, which is not what the cache holds — so an opened resource would go
  // back to the network even though it is saved. Point it at the same key.
  //
  // NOTE: full offline-open reliability additionally needs (a) a service
  // worker cache-match with {ignoreSearch: true} so any token on the URL still
  // hits the entry, and (b) app-shell caching of /library/<uuid>/ itself so
  // the detail page loads at all while offline. Both are an intentional,
  // documented follow-up — deliberately out of scope here.
  function syncOpenButton(offlineEl, cachedUrl) {
    if (!cachedUrl) return;
    var id = offlineEl.getAttribute('data-lib-id');
    var open = id
      ? document.querySelector('[data-lib-open][data-lib-id="' + id + '"]')
      : (offlineEl.parentElement
         && offlineEl.parentElement.querySelector('[data-lib-open]'));
    if (open) open.setAttribute('data-url', cachedUrl);
  }

  function setOfflineLabel(el, saved) {
    el.dataset.saved = saved ? '1' : '';
    el.textContent = saved
      ? (window.gettext ? gettext('Saved — opens offline') : 'Saved — opens offline')
      : (window.gettext ? gettext('Save for offline') : 'Save for offline');
  }

  async function toggleOffline(el) {
    var apiAccess = el.getAttribute('data-api-access');
    var current = el.getAttribute('data-url');
    if (el.dataset.saved) {
      // Delete by the *actual* cached key, not the (possibly stale, freshly
      // re-signed) data-url — an exact-match cache.delete on a mismatched
      // token would silently no-op and leave the entry stranded.
      try {
        var cachedUrl = await findCached(current);
        await AlOffline.deleteMedia([cachedUrl || current]);
      } catch (e) {}
      setOfflineLabel(el, false);
      return;
    }
    el.disabled = true;
    try {
      // Already cached under a different (older) token? Reuse it instead of
      // fetching + storing a second copy that the old entry's token can
      // never be reached to delete again.
      var existing = await findCached(current);
      if (existing) {
        el.setAttribute('data-url', existing);
        syncOpenButton(el, existing);
        setOfflineLabel(el, true);
        return;
      }
      var res = await fetch(apiAccess + '?ttl=offline', {
        headers: token() ? { Authorization: 'Bearer ' + token() } : {},
      });
      if (!res.ok) throw new Error('access ' + res.status);
      var data = await res.json();
      await AlOffline.cacheMedia([data.view_url]);
      el.setAttribute('data-url', data.view_url);   // point future opens at the cached copy
      syncOpenButton(el, data.view_url);
      setOfflineLabel(el, true);
    } catch (e) {
      console.warn('offline save failed', e);
      alert(window.gettext ? gettext('Could not save for offline.') : 'Could not save for offline.');
    } finally {
      el.disabled = false;
    }
  }

  function init() {
    document.querySelectorAll('[data-lib-open]').forEach(function (el) {
      el.addEventListener('click', function () { openResource(el); });
    });
    document.querySelectorAll('[data-lib-offline]').forEach(async function (el) {
      el.hidden = false;                       // reveal only when JS is present
      var cachedUrl = await findCached(el.getAttribute('data-url'));
      if (cachedUrl) {
        el.setAttribute('data-url', cachedUrl);  // future opens/deletes use the real key
        syncOpenButton(el, cachedUrl);           // …and so does "Read here"
        setOfflineLabel(el, true);
      }
      el.addEventListener('click', function () { toggleOffline(el); });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else { init(); }

  window.LibraryReader = { openResource: openResource };
})();

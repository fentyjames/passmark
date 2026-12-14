/* AlCert — help a phone trust the school server's certificate.

   On the school network, Jitsi and (sometimes) live streams are served over
   HTTPS with a certificate signed by the server's own LAN Root CA
   (deploy/make_lan_cert.py, downloaded from /ca.crt). A device that hasn't
   installed that CA can't load them, and the browser gives the page no way to
   tell "untrusted certificate" from "server down". So when a join fails and the
   failing address is a school-network HTTPS host while a CA is available, we
   offer the install with an Install button and steps for this device, then
   let the caller retry.

     const r = await AlCert.check('https://192.168.1.10:8443/');
     if (r === 'retry') return this.join(meeting);   // user installed it: try again
     if (r === 'shown') return;                       // user saw the prompt; stop quietly
     // r === 'n/a': not a certificate problem as far as we can tell

   Config + strings come from base.html (#al-cert-config). Text only, through
   AlDialog. */
(function () {
  'use strict';

  function cfg() {
    try { return JSON.parse((document.getElementById('al-cert-config') || {}).textContent || '{}'); }
    catch (e) { return {}; }
  }

  function platform() {
    const ua = navigator.userAgent || '';
    if (/iPad|iPhone|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return 'ios';
    if (/Android/i.test(ua)) return 'android';
    return 'desktop';
  }

  // Hosts that can only carry a certificate from the school's own CA.
  function isSchoolHost(host) {
    host = (host || '').toLowerCase().replace(/^\[|\]$/g, '');
    if (host.endsWith('.local') || host.endsWith('.lan') || host.endsWith('.home.arpa') || host.endsWith('.ts.net')) return true;
    if (!/^\d+\.\d+\.\d+\.\d+$/.test(host)) return host.indexOf('.') === -1;
    const [a, b] = host.split('.').map(Number);
    return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) ||
           (a === 100 && b >= 64 && b <= 127) || (a === 169 && b === 254);
  }

  // no-cors: any HTTP answer means the TLS handshake succeeded; an untrusted
  // certificate, DNS failure or refused connection all reject.
  async function reachable(url, ms) {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), ms || 6000);
    try {
      await fetch(url, { mode: 'no-cors', cache: 'no-store', credentials: 'omit', signal: ctl.signal });
      return true;
    } catch (e) {
      return false;
    } finally {
      clearTimeout(t);
    }
  }

  function download(href) {
    // iOS Safari offers to install a profile when it navigates to the CA;
    // elsewhere a download keeps the current page (and its retry) open.
    if (platform() === 'ios') { window.location.assign(href); return; }
    const a = document.createElement('a');
    a.href = href;
    a.download = 'passmark-lan-root-ca.crt';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  let open = false;

  async function prompt(url) {
    const c = cfg(), t = c.t || {};
    if (open || !window.AlDialog) return 'shown';
    open = true;
    try {
      const host = new URL(url, location.href).host;
      const first = await AlDialog.confirm({
        icon: 'shield', title: t.title, text: t.text.replace('%(host)s', host),
        confirmText: t.install, cancelText: t.not_now,
      });
      if (!first.isConfirmed) return 'shown';
      download(c.download);
      const steps = t['steps_' + platform()] || t.steps_desktop;
      const again = await AlDialog.confirm({
        icon: 'info', title: t.steps_title, text: steps + '\n\n' + t.more.replace('%(url)s', location.origin + c.help),
        confirmText: t.retry, cancelText: t.close,
      });
      if (!again.isConfirmed) return 'shown';
      if (await reachable(url)) return 'retry';
      await AlDialog.warning(t.still_title, t.still_text);
      return 'shown';
    } finally {
      open = false;
    }
  }

  window.AlCert = {
    isSchoolHost,
    reachable,
    platform,
    /** After a failed load of `url`: 'retry' | 'shown' | 'n/a' (see top). */
    async check(url) {
      const c = cfg();
      let u;
      try { u = new URL(url, location.href); } catch (e) { return 'n/a'; }
      if (!c.available || u.protocol !== 'https:' || !isSchoolHost(u.hostname)) return 'n/a';
      if (await reachable(u.href)) return 'n/a';    // reachable: something else went wrong
      return prompt(u.href);
    },
    /** Open the install prompt directly (e.g. from a help link). */
    offer(url) { return prompt(url || location.href); },
  };
})();

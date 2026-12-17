/* "Continue with Google" on /login/ and /register/ (templates/accounts/_google_signin.html).
 *
 * Google Identity Services renders its own button and hands us a signed ID
 * token; POST /api/v1/auth/google/ verifies it server-side. Outcomes:
 *   tokens        -> store them like a password sign-in and go on
 *   mfa_required  -> the login page's code step takes over (event al-google-mfa)
 *   error         -> shown under the button
 */
(function () {
  'use strict';
  var root = document.querySelector('[data-google-signin]');
  if (!root) return;
  var mode = root.getAttribute('data-mode') === 'signup' ? 'signup' : 'signin';
  var errorEl = root.querySelector('[data-google-error]');
  var busyEl = root.querySelector('[data-google-busy]');
  var t = function (s) { return window.gettext ? window.gettext(s) : s; };

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.hidden = !msg;
  }

  function nextUrl() {
    var raw = new URLSearchParams(window.location.search).get('next');
    if (typeof window.alSafeNext === 'function') return window.alSafeNext(raw) || '/dashboard/?resume=1';
    return '/dashboard/';
  }

  function intent() {
    var sel = document.getElementById('reg-role');
    return sel ? sel.value : 'student';
  }

  async function onCredential(response) {
    showError('');
    busyEl.hidden = false;
    try {
      var res = await fetch('/api/v1/auth/google/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          credential: response.credential,
          intent: intent(),
          remember_me: true,
          device_token: window.Auth ? Auth.deviceToken() : '',
        }),
      });
      var data = await res.json().catch(function () { return {}; });
      if (!res.ok) {
        showError(data.detail || t('Google sign-in did not work. Please try again.'));
        return;
      }
      if (data.mfa_required) {
        if (mode === 'signin') {
          window.dispatchEvent(new CustomEvent('al-google-mfa', { detail: data.mfa_token }));
        } else {
          showError(t('This account uses two-step sign-in. Please continue with Google on the sign-in page.'));
        }
        return;
      }
      Auth.setTokens(data.access, data.refresh);
      // Signed in by the HttpOnly cookies the response just set.
      var me = await fetch('/api/v1/users/me/', { credentials: 'same-origin' });
      if (me.ok) Auth.setUser(await me.json());
      window.location.href = data.created ? '/dashboard/' : nextUrl();
    } catch (e) {
      showError(t('Network error. Please check your connection.'));
    } finally {
      busyEl.hidden = true;
    }
  }

  function render() {
    var g = window.google && window.google.accounts && window.google.accounts.id;
    if (!g) return false;
    g.initialize({
      client_id: root.getAttribute('data-client-id'),
      callback: onCredential,
      ux_mode: 'popup',
      auto_select: false,
      context: mode === 'signup' ? 'signup' : 'signin',
      itp_support: true,
    });
    var slot = root.querySelector('[data-google-button]');
    var dark = (document.documentElement.getAttribute('data-theme') || '') === 'dark';
    g.renderButton(slot, {
      type: 'standard',
      theme: dark ? 'filled_black' : 'outline',
      size: 'large',
      shape: 'rectangular',
      text: mode === 'signup' ? 'signup_with' : 'continue_with',
      logo_alignment: 'center',
      width: Math.min(Math.max(slot.offsetWidth || 320, 200), 400),
      locale: document.documentElement.lang || 'en',
    });
    return true;
  }

  // The Google library loads async: draw the button as soon as it is ready.
  if (!render()) {
    var tries = 0;
    var timer = setInterval(function () {
      if (render() || ++tries > 50) {
        clearInterval(timer);
        if (tries > 50) showError(t('Google sign-in could not load. Check your connection, or use your email and password.'));
      }
    }, 200);
  }
})();

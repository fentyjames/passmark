/* Google and Apple buttons on /login/, /register/ and /profile/
 * (templates/accounts/_social_signin.html, _social_identities.html).
 *
 * The provider hands us a signed ID token carrying our one-time nonce; the
 * server verifies it (apps/accounts/social_views.py). Outcomes:
 *   session       -> cookies are set, go on
 *   mfa_required  -> the login page's code step takes over (event al-social-mfa)
 *   link_required -> an account has this email: ask for its password once
 *   error         -> shown under the buttons
 */
(function () {
  'use strict';
  var t = function (s) { return window.gettext ? window.gettext(s) : s; };
  var NONCE_REFRESH_MS = 15 * 60 * 1000;    // the server accepts one for 30 minutes

  document.querySelectorAll('[data-social-disconnect]').forEach(function (btn) {
    btn.addEventListener('click', async function () {
      var err = document.querySelector('[data-social-disconnect-error]');
      err.hidden = true;
      btn.disabled = true;
      var data = {};
      try {
        var res = await Auth.apiFetch('/api/v1/users/me/sign-in-methods/' + btn.dataset.socialDisconnect + '/',
                                      { method: 'DELETE' });
        if (res && res.ok) { window.location.reload(); return; }
        data = res ? await res.json().catch(function () { return {}; }) : {};
      } catch (e) { /* message below */ }
      err.textContent = data.detail || t('Network error. Please check your connection.');
      err.hidden = false;
      btn.disabled = false;
    });
  });

  var root = document.querySelector('[data-social-signin]');
  if (!root) return;
  var mode = root.dataset.mode;
  var googleId = root.dataset.googleId;
  var appleId = root.dataset.appleId;
  var errorEl = root.querySelector('[data-social-error]');
  var busyEl = root.querySelector('[data-social-busy]');
  var buttons = root.querySelector('[data-social-buttons]');
  var linkForm = root.querySelector('[data-social-link]');
  var nonce = '', nonceAt = 0, appleState = '', linkToken = '', working = false;

  function showError(msg) {
    errorEl.textContent = msg || '';
    errorEl.hidden = !msg;
  }

  function setBusy(on) {
    working = on;
    busyEl.hidden = !on;
  }

  function nextUrl() {
    var raw = new URLSearchParams(window.location.search).get('next');
    if (typeof window.alSafeNext === 'function') return window.alSafeNext(raw) || '/dashboard/?resume=1';
    return '/dashboard/';
  }

  async function post(url, body) {
    var res = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
    return { ok: res.ok, data: await res.json().catch(function () { return {}; }) };
  }

  function showLinkForm(data) {
    linkToken = data.link_token;
    root.querySelector('[data-social-email]').textContent = data.email;
    buttons.hidden = true;
    buttons.style.display = 'none';
    linkForm.hidden = false;
    linkForm.querySelector('input').focus();
  }

  function hideLinkForm() {
    linkToken = '';
    linkForm.hidden = true;
    linkForm.reset();
    buttons.hidden = false;
    buttons.style.display = '';
    showError('');
  }

  // -> true when the page is on its way elsewhere
  async function handle(result) {
    var data = result.data;
    if (!result.ok) {
      showError(data.detail || t('Sign-in did not work. Please try again.'));
      return false;
    }
    if (data.link_required) { showLinkForm(data); return false; }
    if (data.mfa_required) {
      if (mode === 'signin') window.dispatchEvent(new CustomEvent('al-social-mfa', { detail: data.mfa_token }));
      else showError(t('This account uses two-step sign-in. Please continue on the sign-in page.'));
      return false;
    }
    Auth.setTokens();
    // Signed in by the HttpOnly cookies the response just set.
    var me = await fetch('/api/v1/users/me/', { credentials: 'same-origin' });
    if (me.ok) Auth.setUser(await me.json());
    window.location.href = data.created ? '/dashboard/' : nextUrl();
    return true;
  }

  async function onCredential(provider, credential, name) {
    if (working) return;
    showError('');
    setBusy(true);
    var leaving = false;
    try {
      if (mode === 'connect') {
        var pw = document.getElementById('social-connect-password');
        var res = await Auth.apiFetch('/api/v1/users/me/sign-in-methods/' + provider + '/', {
          method: 'POST',
          body: JSON.stringify({ credential: credential, password: pw ? pw.value : '' }),
        });
        var data = res ? await res.json().catch(function () { return {}; }) : {};
        if (res && res.ok) { leaving = true; window.location.reload(); return; }
        showError(data.detail || t('Sign-in did not work. Please try again.'));
      } else {
        var role = document.getElementById('reg-role');
        var remember = document.getElementById('login-remember') || document.getElementById('reg-remember');
        leaving = await handle(await post('/api/v1/auth/' + provider + '/', {
          credential: credential,
          intent: role ? role.value : 'student',
          first_name: (name && name.firstName) || '',
          last_name: (name && name.lastName) || '',
          remember_me: remember ? remember.checked : true,
          device_token: window.Auth ? Auth.deviceToken() : '',
        }));
      }
    } catch (e) {
      showError(t('Network error. Please check your connection.'));
    } finally {
      setBusy(false);
      if (!leaving) refreshNonce();     // each nonce works once
    }
  }

  if (linkForm) {
    linkForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      if (working) return;
      showError('');
      setBusy(true);
      try {
        var result = await post('/api/v1/auth/social/link/',
                                { link_token: linkToken, password: linkForm.querySelector('input').value });
        if (!result.ok && result.data.error_type !== 'password_incorrect') hideLinkForm();
        await handle(result);
      } catch (e) {
        showError(t('Network error. Please check your connection.'));
      } finally {
        setBusy(false);
      }
    });
    root.querySelector('[data-social-cancel]').addEventListener('click', hideLinkForm);
  }

  function drawGoogle() {
    var g = window.google && window.google.accounts && window.google.accounts.id;
    if (!g) return false;
    g.initialize({
      client_id: googleId,
      callback: function (response) { onCredential('google', response.credential); },
      nonce: nonce,
      ux_mode: 'popup',
      auto_select: false,
      context: mode === 'signup' ? 'signup' : 'signin',
      itp_support: true,
    });
    var slot = root.querySelector('[data-google-button]');
    var dark = document.documentElement.getAttribute('data-theme') === 'dark';
    slot.textContent = '';
    g.renderButton(slot, {
      type: 'standard',
      theme: dark ? 'filled_black' : 'outline',
      size: 'large',
      shape: 'rectangular',
      text: mode === 'signup' ? 'signup_with' : 'continue_with',
      logo_alignment: 'center',
      width: Math.min(Math.max(slot.offsetWidth || 320, 200), 375),
      locale: document.documentElement.lang === 'fr' ? 'fr' : 'en',   // as in the script's hl=
    });
    return true;
  }

  function drawApple() {
    if (!window.AppleID || !window.AppleID.auth) return false;
    appleState = Array.from(crypto.getRandomValues(new Uint8Array(16)),
                            function (b) { return b.toString(16).padStart(2, '0'); }).join('');
    AppleID.auth.init({
      clientId: appleId,
      scope: 'name email',
      redirectURI: root.dataset.appleRedirect,
      state: appleState,
      nonce: nonce,
      usePopup: true,
    });
    return true;
  }

  document.addEventListener('AppleIDSignInOnSuccess', function (ev) {
    var auth = ev.detail && ev.detail.authorization;
    var user = ev.detail && ev.detail.user;
    if (!auth && ev.detail && ev.detail.data) { auth = ev.detail.data.authorization; user = ev.detail.data.user; }
    if (!auth || auth.state !== appleState) {
      showError(t('Sign-in did not work. Please try again.'));
      return;
    }
    onCredential('apple', auth.id_token, user && user.name);
  });
  document.addEventListener('AppleIDSignInOnFailure', function (ev) {
    var code = (ev.detail && ev.detail.error) || '';
    if (code === 'popup_closed_by_user' || code === 'user_cancelled_authorize') return;
    showError(t('Sign-in did not work. Please try again.'));
  });

  // The provider scripts load async: draw each button as soon as it can be.
  function draw() {
    var pending = [];
    if (googleId) pending.push(drawGoogle);
    if (appleId) pending.push(drawApple);
    var tries = 0;
    (function attempt() {
      pending = pending.filter(function (fn) { return !fn(); });
      if (!pending.length) return;
      if (++tries > 50) {
        showError(t('A sign-in button could not load. Check your connection, or use your email and password.'));
        return;
      }
      setTimeout(attempt, 200);
    })();
  }

  async function refreshNonce() {
    try {
      var result = await post('/api/v1/auth/social/nonce/');
      if (!result.ok) throw new Error('nonce');
      nonce = result.data.nonce;
      nonceAt = Date.now();
    } catch (e) {
      if (!nonce) showError(t('Google and Apple sign-in could not load. Reload the page, or use your email and password.'));
      return;
    }
    draw();
  }

  function refreshIfOld() {
    if (!working && Date.now() - nonceAt > NONCE_REFRESH_MS) refreshNonce();
  }
  setInterval(refreshIfOld, 60 * 1000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refreshIfOld(); });
  refreshNonce();
})();

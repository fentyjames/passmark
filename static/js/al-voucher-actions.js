/* AlVoucher — receipt preview and "send code to buyer" for sold voucher codes.
 *
 *   AlVoucher.receipt(code)              // opens the PDF receipt in the AlPdf viewer
 *   AlVoucher.send(code).then(updated => …)  // asks for phone / email, sends, resolves
 *                                        // with the updated code row (or null)
 *
 * `code` is a row from /api/v1/exam-bank/codes/ (id, code_hint, buyer_phone,
 * buyer_email, sale_receipt_number, can_send). The full code never reaches
 * the browser here: the server reads its encrypted copy and sends it.
 * Labels come from <script id="al-voucher-i18n" type="application/json">
 * when a page provides one; English otherwise.
 */
(function () {
  'use strict';

  const DEFAULT_T = {
    title: 'Send code to buyer',
    intro: 'The full voucher code is sent by SMS and/or email. Use at least one.',
    phone: 'Buyer phone (SMS)',
    email: 'Buyer email (with receipt)',
    send: 'Send code',
    cancel: 'Cancel',
    sending: 'Sending…',
    sent: 'Code sent',
    receipt: 'Receipt',
    states: { queued: 'queued', sent: 'sent', failed: 'failed', disabled: 'not set up', skipped: '—' },
  };

  function t() {
    const el = document.getElementById('al-voucher-i18n');
    if (!el) return DEFAULT_T;
    try { return Object.assign({}, DEFAULT_T, JSON.parse(el.textContent)); } catch (e) { return DEFAULT_T; }
  }

  function receipt(code) {
    if (!code || !code.id) return;
    const url = '/api/v1/exam-bank/codes/' + code.id + '/receipt/?inline=1';
    const title = t().receipt + ' ' + (code.sale_receipt_number || '');
    if (window.AlPdf && AlPdf.openAuth) {
      AlPdf.openAuth(url, title, {});
    } else {
      window.open(url, '_blank', 'noopener');
    }
  }

  function field(id, label, type, value) {
    const wrap = document.createElement('div');
    wrap.className = 'al-field';
    const l = document.createElement('label');
    l.className = 'al-field__label';
    l.htmlFor = id;
    l.textContent = label;
    const i = document.createElement('input');
    i.id = id;
    i.type = type;
    i.className = 'al-field__control';
    i.value = value || '';
    i.autocomplete = 'off';
    wrap.append(l, i);
    return [wrap, i];
  }

  function send(code) {
    const T = t();
    return new Promise((resolve) => {
      const dlg = document.createElement('dialog');
      dlg.className = 'al-voucher-dlg';
      dlg.setAttribute('aria-labelledby', 'al-vs-title');
      const form = document.createElement('form');
      form.className = 'space-y-3';
      const h = document.createElement('h2');
      h.id = 'al-vs-title';
      h.className = 'text-base font-bold text-text';
      h.textContent = T.title + ' — •••••-••' + (code.code_hint || '');
      const p = document.createElement('p');
      p.className = 'text-xs text-muted';
      p.textContent = T.intro;
      const [pw, phone] = field('al-vs-phone', T.phone, 'tel', code.buyer_phone);
      const [ew, email] = field('al-vs-email', T.email, 'email', code.buyer_email);
      const err = document.createElement('p');
      err.className = 'text-xs text-error';
      err.setAttribute('role', 'alert');
      const row = document.createElement('div');
      row.className = 'flex justify-end gap-2 pt-1';
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.className = 'al-btn al-btn-secondary al-btn-sm';
      cancel.textContent = T.cancel;
      const ok = document.createElement('button');
      ok.type = 'submit';
      ok.className = 'al-btn al-btn-primary al-btn-sm';
      ok.textContent = T.send;
      row.append(cancel, ok);
      form.append(h, p, pw, ew, err, row);
      dlg.append(form);
      document.body.append(dlg);

      let result = null;
      const close = () => { dlg.close(); };
      dlg.addEventListener('close', () => { dlg.remove(); resolve(result); });
      cancel.addEventListener('click', close);
      form.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        err.textContent = '';
        if (!phone.value.trim() && !email.value.trim()) { err.textContent = T.intro; return; }
        ok.disabled = true;
        ok.textContent = T.sending;
        try {
          const res = await Auth.apiFetch('/api/v1/exam-bank/codes/' + code.id + '/send/', {
            method: 'POST',
            body: JSON.stringify({ phone: phone.value.trim(), email: email.value.trim() }),
          });
          if (!res || !res.ok) {
            const body = res ? await res.json().catch(() => ({})) : {};
            err.textContent = (body && body.detail) || 'Error';
            return;
          }
          result = await res.json();
          const d = result.delivery || {};
          close();
          if (window.AlDialog && AlDialog.success) {
            AlDialog.success(T.sent, [
              'SMS: ' + (T.states[d.sms] || d.sms),
              'Email: ' + (T.states[d.email] || d.email),
            ].join(' · '));
          }
        } finally {
          ok.disabled = false;
          ok.textContent = T.send;
        }
      });
      dlg.showModal();
      (phone.value ? email : phone).focus();
    });
  }

  window.AlVoucher = { receipt, send };
})();

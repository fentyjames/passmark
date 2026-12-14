"""Stripe Checkout gateway for PassMark Online (International USD, EUR, GBP cards)."""
import hashlib
import hmac
import json
import time
from decimal import Decimal

from . import base
from .base import Checkout, Field, Gateway, GatewayError, PaymentState, WebhookEvent
from .http import call

API = 'https://api.stripe.com'
API_VERSION = '2024-06-20'
TOLERANCE = 300


def _form(data, prefix=''):
    out = []
    if isinstance(data, dict):
        for k, v in data.items():
            key = f'{prefix}[{k}]' if prefix else str(k)
            out.extend(_form(v, key))
    elif isinstance(data, (list, tuple)):
        for i, v in enumerate(data):
            out.extend(_form(v, f'{prefix}[{i}]'))
    elif isinstance(data, bool):
        out.append((prefix, 'true' if data else 'false'))
    elif data is not None:
        out.append((prefix, str(data)))
    return out


class StripeGateway(Gateway):
    key = 'stripe'
    label = 'Stripe (International Cards — USD, EUR, GBP)'
    method = 'card_stripe'
    currencies = ('USD', 'EUR', 'GBP')
    supports_recurring = False
    supports_refund = True
    docs_url = 'https://docs.stripe.com/payments/checkout'
    public_title = 'International Credit / Debit Card'
    public_subtitle = 'Visa, Mastercard, Amex via Stripe Checkout'
    min_amount = {'USD': Decimal('0.50'), 'EUR': Decimal('0.50'), 'GBP': Decimal('0.30')}
    webhook_events = (
        'checkout.session.completed',
        'checkout.session.async_payment_succeeded',
        'checkout.session.async_payment_failed',
        'checkout.session.expired',
        'charge.refunded',
    )
    fields = (
        Field(
            'secret_key',
            'Secret key',
            secret=True,
            prefix={'sandbox': ('sk_test_', 'rk_test_'), 'live': ('sk_live_', 'rk_live_')},
        ),
        Field(
            'webhook_secret',
            'Webhook signing secret',
            secret=True,
            prefix={'sandbox': ('whsec_',), 'live': ('whsec_',)},
        ),
        Field(
            'currencies',
            'Currencies to offer',
            scope='common',
            kind='multichoice',
            choices=('USD', 'EUR', 'GBP'),
            required=False,
        ),
    )
    onboarding = (
        'Paste your Stripe Secret Key and Webhook Signing Secret (whsec_...).',
        'Register the PassMark Online webhook URL for checkout.session.completed and charge.refunded.',
    )

    def _req(self, method, path, creds, data=None, idem=''):
        headers = {'Stripe-Version': API_VERSION}
        if idem:
            headers['Idempotency-Key'] = idem
        _, body = call(
            method,
            API + path,
            auth=(creds.get('secret_key', ''), ''),
            headers=headers,
            data=_form(data) if data else None,
            request_id_header='Request-Id',
        )
        return body

    def test_connection(self, creds, mode):
        if not creds.get('secret_key'):
            raise GatewayError('missing_credentials', 'Enter the Stripe secret key first.')
        body = self._req('GET', '/v1/balance', creds)
        live = bool(body.get('livemode'))
        if live != (mode == 'live'):
            raise GatewayError('mode_mismatch', f'Stripe key livemode={live} does not match {mode}.')
        return {'ok': True, 'message': 'Connected to Stripe.', 'details': {'livemode': live}}

    def create_checkout(self, order, creds, mode, *, return_url, cancel_url):
        currency = order.currency.upper()
        sep = '&' if '?' in return_url else '?'
        meta = {'order_reference': order.reference, 'plan_code': order.plan.code}
        data = {
            'mode': 'payment',
            'line_items': [
                {
                    'price_data': {
                        'currency': currency.lower(),
                        'unit_amount': base.to_minor(order.amount, currency),
                        'product_data': {'name': f'PassMark Online — {order.plan.name}'[:200]},
                    },
                    'quantity': 1,
                }
            ],
            'success_url': f'{return_url}{sep}session_id={{CHECKOUT_SESSION_ID}}',
            'cancel_url': cancel_url,
            'client_reference_id': order.reference,
            'customer_email': order.user.email or None,
            'metadata': meta,
            'payment_intent_data': {'metadata': meta, 'description': f'PassMark Order {order.reference}'},
        }
        body = self._req('POST', '/v1/checkout/sessions', creds, data, idem=f'pmk-{order.pk}')
        if not body.get('url') or not body.get('id'):
            raise GatewayError('bad_response', 'Stripe did not return a checkout session.')
        return Checkout(redirect_url=body['url'], checkout_id=body['id'])

    def _session_state(self, s):
        status, pay = s.get('status'), s.get('payment_status')
        currency = str(s.get('currency') or '').upper()
        amount = base.from_minor(s['amount_total'], currency) if s.get('amount_total') is not None else None
        txn = s.get('payment_intent') or ''
        if isinstance(txn, dict):
            txn = txn.get('id', '')
        if pay in ('paid', 'no_payment_required') and status == 'complete':
            state = base.PAID
        elif status == 'expired':
            state = base.CANCELLED
        else:
            state = base.PENDING
        return PaymentState(state=state, amount=amount, currency=currency, transaction_id=txn, detail=f'{status}/{pay}')

    def fetch_state(self, order, creds, mode, *, params=None):
        if not order.provider_checkout_id:
            raise GatewayError('no_checkout', 'No Stripe checkout session recorded.')
        s = self._req('GET', f'/v1/checkout/sessions/{order.provider_checkout_id}', creds)
        return self._session_state(s)

    def verify_webhook(self, raw_body, headers, creds, mode):
        secret = creds.get('webhook_secret', '')
        if not secret:
            raise GatewayError('webhook_not_configured', 'No Stripe webhook secret configured.')
        header = headers.get('Stripe-Signature', '') or headers.get('stripe-signature', '')
        ts, sigs = None, []
        for part in header.split(','):
            k, _, v = part.strip().partition('=')
            if k == 't':
                ts = v
            elif k == 'v1':
                sigs.append(v)
        try:
            ts_int = int(ts)
        except (TypeError, ValueError):
            raise GatewayError('bad_signature', 'Malformed Stripe-Signature header.')
        if abs(time.time() - ts_int) > TOLERANCE:
            raise GatewayError('bad_signature', 'Stripe webhook timestamp outside tolerance.')
        expected = hmac.new(secret.encode(), f'{ts}.'.encode() + raw_body, hashlib.sha256).hexdigest()
        if not any(hmac.compare_digest(expected, s) for s in sigs):
            raise GatewayError('bad_signature', 'Stripe webhook signature mismatch.')
        try:
            event = json.loads(raw_body)
        except ValueError:
            raise GatewayError('bad_payload', 'Invalid JSON body.')
        if bool(event.get('livemode')) != (mode == 'live'):
            raise GatewayError('mode_mismatch', 'Event mode mismatch.')
        return event

    def parse_event(self, event):
        etype = event.get('type', '')
        obj = (event.get('data') or {}).get('object') or {}
        ev = WebhookEvent(event_id=str(event.get('id', '')), event_type=etype)
        if etype.startswith('checkout.session.'):
            st = self._session_state(obj)
            if etype == 'checkout.session.async_payment_failed':
                st.state = base.FAILED
            elif etype == 'checkout.session.async_payment_succeeded':
                st.state = base.PAID
            ev.checkout_id = obj.get('id', '')
            ev.reference = obj.get('client_reference_id') or (obj.get('metadata') or {}).get('order_reference', '')
            ev.payment = st
            return ev
        if etype == 'charge.refunded':
            ev.transaction_ids = tuple(x for x in (obj.get('payment_intent'), obj.get('id')) if x)
            full = obj.get('refunded') or obj.get('amount_refunded') == obj.get('amount')
            ev.payment = PaymentState(state=base.REFUNDED if full else base.PAID, detail='refund')
            return ev
        return None

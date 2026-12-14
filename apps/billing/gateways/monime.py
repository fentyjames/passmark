"""Monime hosted checkout for PassMark Online (Sierra Leone: Orange Money, Afrimoney, cards, bank)."""
import base64
import hashlib
import hmac
import json
import time
from decimal import Decimal

from . import base
from .base import Checkout, Field, Gateway, GatewayError, PaymentState, WebhookEvent
from .http import call, safe_token

API = 'https://api.monime.io'
VERSION = 'caph.2025-08-23'


class MonimeGateway(Gateway):
    key = 'monime'
    label = 'Monime (Sierra Leone mobile money, cards & bank)'
    method = 'monime'
    currencies = ('SLE', 'USD')
    supports_recurring = False
    supports_refund = False
    docs_url = 'https://docs.monime.io/'
    public_title = 'Monime Instant Checkout (Sierra Leone)'
    public_subtitle = 'Pay instantly via Orange Money, Afrimoney, local card, or bank'
    min_amount = {'SLE': Decimal('1.00'), 'USD': Decimal('1.00')}
    webhook_events = ('checkout_session.completed', 'checkout_session.cancelled', 'checkout_session.expired')
    fields = (
        Field(
            'space_id',
            'Space ID',
            max_length=100,
            help='Monime dashboard -> Space -> Space ID (Monime-Space-Id header).',
        ),
        Field(
            'access_token',
            'Access token',
            secret=True,
            help='Monime access token (mon_test_... for sandbox, mon_... for live).',
            prefix={'sandbox': ('mon_test_',), 'live': ('mon_',)},
        ),
        Field(
            'webhook_secret',
            'Webhook HMAC secret',
            secret=True,
            help='32–100 character HMAC-SHA256 webhook secret configured in Monime.',
        ),
        Field(
            'currencies',
            'Currencies to offer',
            scope='common',
            kind='multichoice',
            choices=('SLE', 'USD'),
            required=False,
            help='Defaults to SLE and USD.',
        ),
    )
    onboarding = (
        'Open a Monime business account (monime.io) and complete KYB for Sierra Leone mobile money & card settlement.',
        'Create a Space and paste the Space ID, Access Token, and Webhook HMAC Secret.',
    )

    def _headers(self, creds, idem=''):
        h = {
            'Authorization': f"Bearer {creds.get('access_token', '')}",
            'Monime-Space-Id': creds.get('space_id', ''),
            'Monime-Version': VERSION,
            'Content-Type': 'application/json',
        }
        if idem:
            h['Idempotency-Key'] = idem
        return h

    def _check_token(self, creds, mode):
        tok = creds.get('access_token', '')
        if not tok or not creds.get('space_id'):
            raise GatewayError('missing_credentials', 'Enter the Monime Space ID and access token first.')
        if (mode == 'sandbox') != tok.startswith('mon_test_'):
            raise GatewayError('mode_mismatch', f'This token is not a {"test" if mode == "sandbox" else "live"} token.')

    def test_connection(self, creds, mode):
        self._check_token(creds, mode)
        _, body = call(
            'GET',
            API,
            headers={'Authorization': f"Bearer {creds['access_token']}"},
            request_id_header='Monime-Request-Id',
        )
        status = body.get('status') or {}
        if not status.get('isAuthenticated'):
            raise GatewayError('http_401', 'Monime rejected the access token.')
        env = status.get('environment', '')
        if env and env != ('test' if mode == 'sandbox' else 'live'):
            raise GatewayError('mode_mismatch', f'Monime reports this token is for the {env} environment.')
        call('GET', API + '/v1/financial-accounts', headers=self._headers(creds), request_id_header='Monime-Request-Id')
        return {
            'ok': True,
            'message': 'Connected to Monime Space.',
            'details': {'environment': env, 'api_version': safe_token(body.get('apiVersion'))},
        }

    def create_checkout(self, order, creds, mode, *, return_url, cancel_url):
        self._check_token(creds, mode)
        if len(return_url) > 255 or len(cancel_url) > 255:
            raise GatewayError('url_too_long', 'The return URL exceeds Monime limits.')
        currency = order.currency.upper()
        body = {
            'name': f'PassMark Online — {order.plan.name}'[:150],
            'description': f'PassMark Online exam subscription/pack ({order.reference})'[:500],
            'lineItems': [
                {
                    'type': 'custom',
                    'name': order.plan.name[:120],
                    'quantity': 1,
                    'price': {'currency': currency, 'value': base.to_minor(order.amount, currency)},
                }
            ],
            'successUrl': return_url,
            'cancelUrl': cancel_url,
            'reference': order.reference,
            'metadata': {'order_reference': order.reference, 'plan_code': order.plan.code},
        }
        _, resp = call(
            'POST',
            API + '/v1/checkout-sessions',
            headers=self._headers(creds, f'pmk-{order.pk}'),
            json=body,
            request_id_header='Monime-Request-Id',
        )
        res = resp.get('result') or {}
        if not res.get('id') or not res.get('redirectUrl'):
            raise GatewayError('bad_response', 'Monime did not return a checkout URL.')
        return Checkout(redirect_url=res['redirectUrl'], checkout_id=res['id'])

    def fetch_state(self, order, creds, mode, *, params=None):
        self._check_token(creds, mode)
        if not order.provider_checkout_id:
            raise GatewayError('no_checkout', 'This order has no Monime checkout session ID.')
        _, resp = call(
            'GET',
            API + f'/v1/checkout-sessions/{order.provider_checkout_id}',
            headers=self._headers(creds),
            request_id_header='Monime-Request-Id',
        )
        s = resp.get('result') or {}
        status = s.get('status', '')
        amount, currency = None, ''
        items = s.get('lineItems')
        if isinstance(items, dict):
            items = items.get('data')
        if isinstance(items, list) and items:
            try:
                currency = str(items[0]['price']['currency']).upper()
                amount = base.from_minor(
                    sum(int(i['price']['value']) * int(i.get('quantity') or 1) for i in items),
                    currency,
                )
            except (KeyError, TypeError, ValueError):
                amount, currency = None, ''
        state = {
            'completed': base.PAID,
            'cancelled': base.CANCELLED,
            'expired': base.CANCELLED,
        }.get(status, base.PENDING)
        return PaymentState(
            state=state,
            amount=amount,
            currency=currency,
            transaction_id=s.get('orderNumber', '') or '',
            detail=f'session {safe_token(status)}',
        )

    def verify_webhook(self, raw_body, headers, creds, mode):
        secret = creds.get('webhook_secret', '')
        if not secret:
            raise GatewayError('webhook_not_configured', 'No Monime webhook secret configured.')
        header = headers.get('Monime-Signature', '') or headers.get('monime-signature', '')
        ts = sig = ''
        for part in header.split(','):
            k, _, v = part.strip().partition('=')
            if k == 't':
                ts = v
            elif k == 'v1':
                sig = v
        try:
            ts_int = int(ts)
        except ValueError:
            raise GatewayError('bad_signature', 'Missing or malformed Monime-Signature header.')
        now = time.time()
        if now - ts_int > 300 or ts_int - now > 60:
            raise GatewayError('bad_signature', 'Webhook timestamp is outside the allowed window.')
        expected = base64.b64encode(
            hmac.new(secret.encode(), f'{ts}_'.encode() + raw_body, hashlib.sha256).digest()
        ).decode()
        if not sig or not hmac.compare_digest(expected, sig):
            raise GatewayError('bad_signature', 'Monime webhook signature mismatch.')
        try:
            return json.loads(raw_body)
        except ValueError:
            raise GatewayError('bad_payload', 'Webhook body is not valid JSON.')

    def parse_event(self, event):
        meta = event.get('event') or {}
        name = meta.get('name', '')
        if not name.startswith('checkout_session.'):
            return None
        data = event.get('data') or {}
        obj = event.get('object') or {}
        return WebhookEvent(
            event_id=str(meta.get('id', '')),
            event_type=name,
            checkout_id=data.get('id') or obj.get('id', ''),
            reference=data.get('reference') or obj.get('reference', ''),
            refetch=True,
        )

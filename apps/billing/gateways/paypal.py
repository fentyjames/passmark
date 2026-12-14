"""PayPal Orders v2 gateway for PassMark Online."""
import hashlib
import json
from decimal import Decimal

from django.core.cache import cache

from . import base
from .base import Checkout, Field, Gateway, GatewayError, PaymentState, WebhookEvent
from .http import call, safe_token

HOSTS = {'sandbox': 'https://api-m.sandbox.paypal.com', 'live': 'https://api-m.paypal.com'}
_SIG_HEADERS = {
    'auth_algo': 'PAYPAL-AUTH-ALGO',
    'cert_url': 'PAYPAL-CERT-URL',
    'transmission_id': 'PAYPAL-TRANSMISSION-ID',
    'transmission_sig': 'PAYPAL-TRANSMISSION-SIG',
    'transmission_time': 'PAYPAL-TRANSMISSION-TIME',
}


class PayPalGateway(Gateway):
    key = 'paypal'
    label = 'PayPal (USD, EUR, GBP)'
    method = 'paypal'
    currencies = ('USD', 'EUR', 'GBP')
    supports_recurring = False
    supports_refund = True
    docs_url = 'https://developer.paypal.com/docs/checkout/'
    public_title = 'PayPal'
    public_subtitle = 'PayPal wallet or international card'
    min_amount = {'USD': Decimal('1.00'), 'EUR': Decimal('1.00'), 'GBP': Decimal('1.00')}
    webhook_events = ('CHECKOUT.ORDER.APPROVED', 'PAYMENT.CAPTURE.COMPLETED', 'PAYMENT.CAPTURE.REFUNDED')
    fields = (
        Field('client_id', 'Client ID', max_length=200),
        Field('client_secret', 'Client secret', secret=True),
        Field('webhook_id', 'Webhook ID', max_length=64),
        Field(
            'currencies',
            'Currencies to offer',
            scope='common',
            kind='multichoice',
            choices=('USD', 'EUR', 'GBP'),
            required=False,
        ),
    )

    def _token(self, creds, mode, *, fresh=False):
        cid, secret = creds.get('client_id', ''), creds.get('client_secret', '')
        if not cid or not secret:
            raise GatewayError('missing_credentials', 'Enter PayPal Client ID and secret.')
        ck = 'passmark:paypal:tok:' + hashlib.sha256(f'{mode}|{cid}|{secret}'.encode()).hexdigest()[:32]
        if not fresh:
            tok = cache.get(ck)
            if tok:
                return tok
        _, body = call(
            'POST',
            HOSTS[mode] + '/v1/oauth2/token',
            auth=(cid, secret),
            data={'grant_type': 'client_credentials'},
            headers={'Accept': 'application/json'},
            request_id_header='Paypal-Debug-Id',
        )
        tok = body.get('access_token')
        if not tok:
            raise GatewayError('bad_response', 'PayPal did not return an access token.')
        cache.set(ck, tok, max(int(body.get('expires_in') or 300) - 120, 60))
        return tok

    def _req(self, method, path, creds, mode, *, json_body=None, data=None, idem=''):
        headers = {
            'Authorization': f'Bearer {self._token(creds, mode)}',
            'Content-Type': 'application/json',
            'Prefer': 'return=representation',
        }
        if idem:
            headers['PayPal-Request-Id'] = idem
        _, body = call(
            method,
            HOSTS[mode] + path,
            headers=headers,
            json=json_body if data is None else None,
            data=data,
            request_id_header='Paypal-Debug-Id',
        )
        return body

    def test_connection(self, creds, mode):
        self._token(creds, mode, fresh=True)
        return {'ok': True, 'message': f'Connected to PayPal ({mode}).', 'details': {'environment': mode}}

    def create_checkout(self, order, creds, mode, *, return_url, cancel_url):
        currency = order.currency.upper()
        body = {
            'intent': 'CAPTURE',
            'purchase_units': [
                {
                    'reference_id': order.reference,
                    'custom_id': order.reference,
                    'invoice_id': order.reference,
                    'description': f'PassMark Online — {order.plan.name}'[:127],
                    'amount': {'currency_code': currency, 'value': f'{order.amount:.2f}'},
                }
            ],
            'payment_source': {
                'paypal': {
                    'experience_context': {
                        'brand_name': 'PassMark Online',
                        'shipping_preference': 'NO_SHIPPING',
                        'user_action': 'PAY_NOW',
                        'return_url': return_url,
                        'cancel_url': cancel_url,
                    }
                }
            },
        }
        resp = self._req('POST', '/v2/checkout/orders', creds, mode, json_body=body, idem=f'pmk-{order.pk}')
        link = next((l.get('href') for l in resp.get('links', []) if l.get('rel') in ('payer-action', 'approve')), '')
        if not resp.get('id') or not link:
            raise GatewayError('bad_response', 'PayPal did not return an approval URL.')
        return Checkout(redirect_url=link, checkout_id=resp['id'])

    def fetch_state(self, order, creds, mode, *, params=None):
        if not order.provider_checkout_id:
            raise GatewayError('no_checkout', 'No PayPal order ID recorded.')
        oid = order.provider_checkout_id
        resp = self._req('GET', f'/v2/checkout/orders/{oid}', creds, mode)
        if resp.get('status') == 'APPROVED':
            resp = self._req('POST', f'/v2/checkout/orders/{oid}/capture', creds, mode, data='{}', idem=f'cap-{order.pk}')
        units = resp.get('purchase_units') or [{}]
        caps = ((units[0].get('payments') or {}).get('captures')) or []
        if caps:
            cap = caps[0]
            amt = cap.get('amount') or {}
            cstat = cap.get('status', '')
            state = {'COMPLETED': base.PAID, 'REFUNDED': base.REFUNDED}.get(cstat, base.PENDING)
            return PaymentState(
                state=state,
                amount=Decimal(str(amt.get('value', '0'))),
                currency=str(amt.get('currency_code', '')).upper(),
                transaction_id=cap.get('id', ''),
                detail=f'capture {safe_token(cstat)}',
            )
        return PaymentState(state=base.PENDING, detail=safe_token(resp.get('status')))

    def verify_webhook(self, raw_body, headers, creds, mode):
        webhook_id = creds.get('webhook_id', '')
        if not webhook_id or not creds.get('client_secret'):
            raise GatewayError('webhook_not_configured', 'PayPal Webhook ID missing.')
        parts = {k: headers.get(h, '') or headers.get(h.title(), '') for k, h in _SIG_HEADERS.items()}
        if not all(parts.values()):
            raise GatewayError('bad_signature', 'PayPal signature headers missing.')
        event = json.loads(raw_body)
        prefix = json.dumps({**parts, 'webhook_id': webhook_id})[:-1]
        payload = (prefix + ', "webhook_event": ').encode() + raw_body + b'}'
        result = self._req('POST', '/v1/notifications/verify-webhook-signature', creds, mode, data=payload)
        if result.get('verification_status') != 'SUCCESS':
            raise GatewayError('bad_signature', 'PayPal webhook signature verification failed.')
        return event

    def parse_event(self, event):
        etype = event.get('event_type', '')
        r = event.get('resource') or {}
        if etype == 'CHECKOUT.ORDER.APPROVED':
            units = r.get('purchase_units') or [{}]
            return WebhookEvent(
                event_id=str(event.get('id', '')),
                event_type=etype,
                checkout_id=r.get('id', ''),
                reference=units[0].get('custom_id', ''),
                refetch=True,
            )
        if etype == 'PAYMENT.CAPTURE.COMPLETED':
            amt = r.get('amount') or {}
            return WebhookEvent(
                event_id=str(event.get('id', '')),
                event_type=etype,
                reference=r.get('custom_id') or r.get('invoice_id') or '',
                payment=PaymentState(
                    state=base.PAID,
                    amount=Decimal(str(amt.get('value', '0'))),
                    currency=str(amt.get('currency_code', '')).upper(),
                    transaction_id=r.get('id', ''),
                ),
            )
        return None

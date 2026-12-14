"""Flutterwave gateway for PassMark Online (Nigeria, Ghana, Sierra Leone & Pan-African payments)."""
import hmac
import json
from decimal import Decimal

from . import base
from .base import Checkout, Field, Gateway, GatewayError, PaymentState, WebhookEvent
from .http import call, safe_token

API = 'https://api.flutterwave.com'


class FlutterwaveGateway(Gateway):
    key = 'flutterwave'
    label = 'Flutterwave (West Africa NGN, GHS, SLE & USD)'
    method = 'flutterwave'
    currencies = ('NGN', 'GHS', 'SLE', 'USD')
    supports_recurring = False
    supports_refund = False
    docs_url = 'https://developer.flutterwave.com/docs'
    public_title = 'Flutterwave (West Africa Cards & Mobile Money)'
    public_subtitle = 'Cards, Bank Transfer, USSD & Mobile Money across NG, GH, SL'
    min_amount = {
        'NGN': Decimal('100.00'),
        'GHS': Decimal('1.00'),
        'SLE': Decimal('5.00'),
        'USD': Decimal('1.00'),
    }
    webhook_events = ('charge.completed',)
    fields = (
        Field(
            'secret_key',
            'Secret Key',
            secret=True,
            help='Flutterwave Dashboard -> Settings -> API Keys (FLWSECK_TEST-... or FLWSECK-...).',
            prefix={'sandbox': ('FLWSECK_TEST-',), 'live': ('FLWSECK-',)},
        ),
        Field(
            'webhook_hash',
            'Webhook Secret Hash',
            secret=True,
            help='Flutterwave Dashboard -> Settings -> Webhooks -> Secret Hash (sent in verif-hash header).',
        ),
        Field(
            'currencies',
            'Currencies to offer',
            scope='common',
            kind='multichoice',
            choices=('NGN', 'GHS', 'SLE', 'USD'),
            required=False,
        ),
    )
    onboarding = (
        'Open a Flutterwave business account and copy your Secret Key.',
        'Configure a strong 32+ character Webhook Secret Hash in Flutterwave Webhooks and paste it here.',
    )

    def _headers(self, creds):
        tok = creds.get('secret_key', '')
        if not tok:
            raise GatewayError('missing_credentials', 'Enter the Flutterwave Secret Key first.')
        return {'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json'}

    def test_connection(self, creds, mode):
        headers = self._headers(creds)
        tok = creds['secret_key']
        if (mode == 'sandbox') != tok.startswith('FLWSECK_TEST-'):
            raise GatewayError('mode_mismatch', f'Key does not match {mode} mode.')
        _, body = call('GET', API + '/v3/balances', headers=headers)
        if body.get('status') != 'success':
            raise GatewayError('http_401', 'Flutterwave did not confirm credentials.')
        return {'ok': True, 'message': f'Connected to Flutterwave ({mode}).', 'details': {'mode': mode}}

    def create_checkout(self, order, creds, mode, *, return_url, cancel_url):
        headers = self._headers(creds)
        currency = order.currency.upper()
        payload = {
            'tx_ref': order.reference,
            'amount': f'{order.amount:.2f}',
            'currency': currency,
            'redirect_url': return_url,
            'customer': {
                'email': order.user.email or f'{order.user.pk}@passmark.online',
                'name': order.user.get_full_name() or order.user.email,
            },
            'customizations': {
                'title': 'PassMark Online',
                'description': f'{order.plan.name} ({order.reference})',
            },
            'meta': {'order_reference': order.reference, 'plan_code': order.plan.code},
        }
        _, resp = call('POST', API + '/v3/payments', headers=headers, json=payload)
        link = (resp.get('data') or {}).get('link')
        if not link:
            raise GatewayError('bad_response', 'Flutterwave did not return a hosted payment link.')
        return Checkout(redirect_url=link, checkout_id=order.reference)

    def fetch_state(self, order, creds, mode, *, params=None):
        headers = self._headers(creds)
        _, resp = call(
            'GET',
            f'{API}/v3/transactions/verify_by_reference?tx_ref={order.reference}',
            headers=headers,
        )
        data = resp.get('data') or {}
        st = str(data.get('status') or '').lower()
        currency = str(data.get('currency') or '').upper()
        amt_val = data.get('charged_amount') if data.get('charged_amount') is not None else data.get('amount')
        amount = Decimal(str(amt_val)) if amt_val is not None else None
        state = {
            'successful': base.PAID,
            'failed': base.FAILED,
            'cancelled': base.CANCELLED,
        }.get(st, base.PENDING)
        return PaymentState(
            state=state,
            amount=amount,
            currency=currency,
            transaction_id=str(data.get('id') or ''),
            detail=f'flutterwave {safe_token(st)}',
        )

    def verify_webhook(self, raw_body, headers, creds, mode):
        secret = creds.get('webhook_hash', '')
        if not secret:
            raise GatewayError('webhook_not_configured', 'No Flutterwave webhook secret hash configured.')
        sig = headers.get('Verif-Hash', '') or headers.get('verif-hash', '')
        if not sig or not hmac.compare_digest(secret, sig):
            raise GatewayError('bad_signature', 'Invalid Flutterwave verif-hash header.')
        try:
            return json.loads(raw_body)
        except ValueError:
            raise GatewayError('bad_payload', 'Webhook body is not valid JSON.')

    def parse_event(self, event):
        etype = str(event.get('event') or '')
        data = event.get('data') or {}
        if etype != 'charge.completed':
            return None
        tx_id = str(data.get('id') or '')
        ref = str(data.get('tx_ref') or '')
        return WebhookEvent(
            event_id=f'flw:{etype}:{tx_id or ref}',
            event_type=etype,
            reference=ref,
            transaction_ids=(tx_id,) if tx_id else (),
            refetch=True,  # Always verify server-to-server against Flutterwave /verify_by_reference
        )

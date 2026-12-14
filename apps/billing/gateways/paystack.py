"""Paystack gateway for PassMark Online (Nigeria NGN & Ghana GHS Mobile Money, Cards, Bank, USSD)."""
import hashlib
import hmac
import json
from decimal import Decimal

from . import base
from .base import Checkout, Field, Gateway, GatewayError, PaymentState, WebhookEvent
from .http import call, safe_token

API = 'https://api.paystack.co'


class PaystackGateway(Gateway):
    key = 'paystack'
    label = 'Paystack (Nigeria NGN & Ghana GHS MoMo / Cards / Bank)'
    method = 'paystack'
    currencies = ('NGN', 'GHS', 'USD')
    supports_recurring = False
    supports_refund = True
    docs_url = 'https://paystack.com/docs/payments/'
    public_title = 'Paystack (Nigeria & Ghana)'
    public_subtitle = 'Cards, Bank Transfer, USSD (NGN) & MTN/Telecel/AirtelTigo MoMo (GHS)'
    min_amount = {'NGN': Decimal('100.00'), 'GHS': Decimal('1.00'), 'USD': Decimal('1.00')}
    webhook_events = ('charge.success', 'refund.processed')
    fields = (
        Field(
            'secret_key',
            'Secret Key',
            secret=True,
            help='Paystack Dashboard -> Settings -> API Keys & Webhooks (sk_test_... or sk_live_...).',
            prefix={'sandbox': ('sk_test_',), 'live': ('sk_live_',)},
        ),
        Field(
            'currencies',
            'Currencies to offer',
            scope='common',
            kind='multichoice',
            choices=('NGN', 'GHS', 'USD'),
            required=False,
            help='Defaults to NGN, GHS, and USD.',
        ),
    )
    onboarding = (
        'Create and verify a Paystack business account for Nigeria or Ghana.',
        'Paste your Secret Key (Paystack signs webhooks using the same Secret Key via X-Paystack-Signature HMAC-SHA512).',
        'Add the webhook URL shown below in Paystack Settings -> API Keys & Webhooks.',
    )

    def _headers(self, creds):
        tok = creds.get('secret_key', '')
        if not tok:
            raise GatewayError('missing_credentials', 'Enter the Paystack Secret Key first.')
        return {'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json'}

    def test_connection(self, creds, mode):
        headers = self._headers(creds)
        tok = creds['secret_key']
        if (mode == 'sandbox') != tok.startswith('sk_test_'):
            raise GatewayError('mode_mismatch', f'Key does not match {mode} mode.')
        _, body = call('GET', API + '/balance', headers=headers)
        if not body.get('status'):
            raise GatewayError('http_401', 'Paystack did not confirm credentials.')
        return {'ok': True, 'message': f'Connected to Paystack ({mode}).', 'details': {'mode': mode}}

    def create_checkout(self, order, creds, mode, *, return_url, cancel_url):
        headers = self._headers(creds)
        currency = order.currency.upper()
        payload = {
            'email': order.user.email or f'{order.user.pk}@passmark.online',
            'amount': base.to_minor(order.amount, currency),
            'currency': currency,
            'reference': order.reference,
            'callback_url': return_url,
            'metadata': {
                'order_reference': order.reference,
                'plan_code': order.plan.code,
                'cancel_action': cancel_url,
            },
        }
        _, resp = call('POST', API + '/transaction/initialize', headers=headers, json=payload)
        data = resp.get('data') or {}
        url = data.get('authorization_url')
        ref = data.get('access_code') or data.get('reference') or order.reference
        if not url:
            raise GatewayError('bad_response', 'Paystack did not return an authorization URL.')
        return Checkout(redirect_url=url, checkout_id=str(ref))

    def fetch_state(self, order, creds, mode, *, params=None):
        headers = self._headers(creds)
        _, resp = call('GET', f'{API}/transaction/verify/{order.reference}', headers=headers)
        data = resp.get('data') or {}
        st = str(data.get('status') or '').lower()
        currency = str(data.get('currency') or order.currency).upper()
        amt_raw = data.get('amount')
        amount = base.from_minor(amt_raw, currency) if amt_raw is not None else None
        state = {
            'success': base.PAID,
            'failed': base.FAILED,
            'abandoned': base.CANCELLED,
            'reversed': base.REFUNDED,
        }.get(st, base.PENDING)
        return PaymentState(
            state=state,
            amount=amount,
            currency=currency,
            transaction_id=str(data.get('id') or order.reference),
            detail=f'paystack {safe_token(st)}',
        )

    def verify_webhook(self, raw_body, headers, creds, mode):
        secret = creds.get('secret_key', '')
        if not secret:
            raise GatewayError('webhook_not_configured', 'No Paystack secret key configured.')
        sig = headers.get('X-Paystack-Signature', '') or headers.get('x-paystack-signature', '')
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()
        if not sig or not hmac.compare_digest(expected, sig):
            raise GatewayError('bad_signature', 'Invalid X-Paystack-Signature header.')
        try:
            return json.loads(raw_body)
        except ValueError:
            raise GatewayError('bad_payload', 'Webhook body is not valid JSON.')

    def parse_event(self, event):
        etype = str(event.get('event') or '')
        data = event.get('data') or {}
        if etype == 'charge.success':
            currency = str(data.get('currency') or '').upper()
            amt_raw = data.get('amount')
            amount = base.from_minor(amt_raw, currency) if (amt_raw is not None and currency) else None
            tx_id = str(data.get('id') or '')
            ref = str(data.get('reference') or '')
            return WebhookEvent(
                event_id=f'paystack:{etype}:{tx_id or ref}',
                event_type=etype,
                reference=ref,
                transaction_ids=(tx_id,) if tx_id else (),
                payment=PaymentState(
                    state=base.PAID,
                    amount=amount,
                    currency=currency,
                    transaction_id=tx_id or ref,
                    detail='paystack charge.success',
                ),
            )
        if etype == 'refund.processed':
            tx_ref = str(data.get('transaction_reference') or '')
            return WebhookEvent(
                event_id=f"paystack:{etype}:{data.get('id') or tx_ref}",
                event_type=etype,
                reference=tx_ref,
                payment=PaymentState(state=base.REFUNDED, detail='paystack refund.processed'),
            )
        return None

"""Provider interface for PassMark Online payment gateways."""
from dataclasses import dataclass, field as dc_field
from decimal import Decimal, ROUND_HALF_UP

from .http import GatewayError  # noqa: F401

PAID = 'paid'
PENDING = 'pending'
FAILED = 'failed'
CANCELLED = 'cancelled'
REFUNDED = 'refunded'
DISPUTED = 'disputed'

ZERO_DECIMAL = {'JPY', 'KRW', 'XOF', 'XAF', 'UGX', 'RWF', 'GNF', 'VND', 'CLP', 'PYG', 'KMF', 'DJF', 'MGA'}


def to_minor(amount, currency):
    amount = Decimal(str(amount))
    if currency.upper() in ZERO_DECIMAL:
        return int(amount.quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return int((amount * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def from_minor(value, currency):
    value = Decimal(int(value))
    if currency.upper() in ZERO_DECIMAL:
        return value
    return (value / 100).quantize(Decimal('0.01'))


@dataclass
class Field:
    name: str
    label: str
    secret: bool = False
    required: bool = True
    scope: str = 'mode'
    help: str = ''
    kind: str = 'text'
    choices: tuple = ()
    max_length: int = 255
    prefix: dict = dc_field(default_factory=dict)

    def describe(self):
        return {
            'name': self.name,
            'label': self.label,
            'secret': self.secret,
            'required': self.required,
            'scope': self.scope,
            'help': self.help,
            'kind': self.kind,
            'choices': list(self.choices),
            'max_length': self.max_length,
        }


@dataclass
class Checkout:
    redirect_url: str
    checkout_id: str
    subscription_id: str = ''


@dataclass
class PaymentState:
    state: str
    amount: Decimal = None
    currency: str = ''
    transaction_id: str = ''
    detail: str = ''
    subscription_id: str = ''


@dataclass
class WebhookEvent:
    event_id: str
    event_type: str
    checkout_id: str = ''
    reference: str = ''
    transaction_ids: tuple = ()
    subscription_id: str = ''
    payment: PaymentState = None
    subscription_ended: bool = False
    renewal: bool = False
    renewal_invoice_id: str = ''
    refetch: bool = False


class Gateway:
    key = ''
    label = ''
    kind = 'online'
    method = ''
    currencies = ()
    supports_recurring = False
    supports_refund = False
    has_modes = True
    fields = ()
    onboarding = ()
    docs_url = ''
    webhook_events = ()
    public_title = ''
    public_subtitle = ''
    min_amount = {}

    def test_connection(self, creds, mode):
        raise NotImplementedError

    def create_checkout(self, order, creds, mode, *, return_url, cancel_url):
        raise NotImplementedError

    def fetch_state(self, order, creds, mode, *, params=None):
        raise NotImplementedError

    def cancel(self, order, creds, mode):
        return None

    def refund(self, order, creds, mode):
        raise GatewayError(
            'refund_unsupported',
            'This provider has no automated refund API here; refund in the provider dashboard first.',
        )

    def verify_webhook(self, raw_body, headers, creds, mode):
        raise NotImplementedError

    def parse_event(self, event):
        raise NotImplementedError

    def describe(self):
        return {
            'key': self.key,
            'label': self.label,
            'kind': self.kind,
            'method': self.method,
            'currencies': list(self.currencies),
            'supports_recurring': self.supports_recurring,
            'supports_refund': self.supports_refund,
            'has_modes': self.has_modes,
            'fields': [f.describe() for f in self.fields],
            'onboarding': list(self.onboarding),
            'docs_url': self.docs_url,
            'webhook_events': list(self.webhook_events),
        }

"""Manual Mobile Money & Bank Transfer gateways for PassMark Online."""
import re

from .base import Field, Gateway, GatewayError

_CURRENCY = re.compile(r'^[A-Z]{3}$')


class _MobileTill(Gateway):
    kind = 'manual'
    has_modes = False
    currencies = ('SLE',)
    ussd_default = ''
    fields = (
        Field('account_name', 'Registered merchant / account name', scope='common', max_length=120),
        Field('merchant_code', 'Merchant code or till number', scope='common', max_length=60),
        Field('ussd_code', 'USSD code', scope='common', max_length=20, required=False),
        Field('instructions', 'Payment steps (one per line)', scope='common', kind='textarea', max_length=1500, required=False),
    )

    def _default_steps(self, opts):
        ussd = opts.get('ussd_code') or self.ussd_default
        return [
            f'Dial {ussd} on your phone.' if ussd else 'Open your mobile money menu.',
            'Select "Pay Merchant".',
            f"Enter merchant code {opts.get('merchant_code', '')}.",
            'Enter the plan amount and use your PassMark order reference as note.',
            'Submit your SMS transaction ID below for quick verification.',
        ]

    def public_details(self, opts):
        steps = [s.strip() for s in (opts.get('instructions') or '').splitlines() if s.strip()]
        return {
            'account_name': opts.get('account_name', ''),
            'merchant_code': opts.get('merchant_code', ''),
            'ussd_code': opts.get('ussd_code') or self.ussd_default,
            'steps': steps or self._default_steps(opts),
        }

    def test_connection(self, opts, mode):
        missing = [f.label for f in self.fields if f.required and not opts.get(f.name)]
        if missing:
            raise GatewayError('missing_details', 'Fill in: ' + ', '.join(missing) + '.')
        return {'ok': True, 'message': 'Merchant details ready for manual verification.', 'details': {}}


class OrangeMoneyGateway(_MobileTill):
    key = 'orange_money'
    label = 'Orange Money Sierra Leone (Merchant Till)'
    method = 'orange_money'
    ussd_default = '*144#'
    public_title = 'Orange Money (*144#)'
    public_subtitle = 'Pay to merchant till & submit transaction reference'


class AfrimoneyGateway(_MobileTill):
    key = 'afrimoney'
    label = 'Afrimoney Sierra Leone (Merchant Till)'
    method = 'afrimoney'
    ussd_default = '*161#'
    public_title = 'Afrimoney (*161#)'
    public_subtitle = 'Pay to merchant code & submit transaction reference'


class BankTransferGateway(Gateway):
    key = 'bank_transfer'
    label = 'Bank Transfer (SL / NG / GH / International)'
    kind = 'manual'
    method = 'bank_transfer'
    has_modes = False
    public_title = 'Bank Transfer'
    public_subtitle = 'Direct bank deposit or transfer with receipt upload'
    fields = (
        Field(
            'accounts',
            'Bank accounts (one per line)',
            scope='common',
            kind='textarea',
            max_length=3000,
            help='Format: Bank name | Account name | Account number | Currency | SWIFT/BIC | Branch',
        ),
    )

    @staticmethod
    def parse_accounts(text):
        accounts, errors = [], []
        for n, line in enumerate((text or '').splitlines(), 1):
            if not line.strip():
                continue
            parts = [p.strip() for p in line.split('|')]
            parts += [''] * (6 - len(parts))
            bank, name, number, currency, swift, branch = parts[:6]
            currency = currency.upper()
            if not bank or not name or not number or not _CURRENCY.match(currency):
                errors.append(f'Line {n}: requires Bank | Account Name | Number | 3-letter Currency.')
                continue
            accounts.append({
                'bank_name': bank,
                'account_name': name,
                'account_number': number,
                'currency': currency,
                'swift_code': swift,
                'branch': branch,
            })
        if len(accounts) > 8:
            errors.append('At most 8 bank accounts.')
        return accounts, errors

    def currencies_for(self, opts):
        accounts, _ = self.parse_accounts(opts.get('accounts', ''))
        return sorted({a['currency'] for a in accounts})

    def public_details(self, opts):
        accounts, _ = self.parse_accounts(opts.get('accounts', ''))
        return {'accounts': accounts}

    def test_connection(self, opts, mode):
        accounts, errors = self.parse_accounts(opts.get('accounts', ''))
        if errors:
            raise GatewayError('invalid_details', ' '.join(errors))
        if not accounts:
            raise GatewayError('missing_details', 'Add at least one bank account.')
        return {'ok': True, 'message': f'{len(accounts)} bank account(s) configured.', 'details': {}}

"""Outbound HTTPS caller for PassMark Online payment gateways."""
import logging
import re
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

TIMEOUT = 20
ALLOWED_HOSTS = {
    'api.monime.io',
    'api.paystack.co',
    'api.flutterwave.com',
    'api.stripe.com',
    'api-m.paypal.com',
    'api-m.sandbox.paypal.com',
}
_SAFE = re.compile(r'[^A-Za-z0-9_.:\-]')


class GatewayError(Exception):
    def __init__(self, code, message='', *, http_status=None, provider_code='', request_id=''):
        super().__init__(code)
        self.code = code
        self.message = message or code
        self.http_status = http_status
        self.provider_code = safe_token(provider_code)
        self.request_id = safe_token(request_id)

    def as_dict(self):
        d = {'ok': False, 'code': self.code, 'message': self.message}
        if self.http_status:
            d['http_status'] = self.http_status
        if self.provider_code:
            d['provider_code'] = self.provider_code
        if self.request_id:
            d['request_id'] = self.request_id
        return d


def safe_token(value, limit=80):
    return _SAFE.sub('', str(value or ''))[:limit]


_STATUS_MESSAGES = {
    400: 'The provider refused the request as invalid.',
    401: 'The provider rejected the credentials (wrong key or wrong mode).',
    403: 'The credentials are valid but lack permission for this operation.',
    404: 'The provider could not find that resource.',
    409: 'The provider reported a conflict.',
    422: 'The provider could not process the request (check amounts, currency, and account setup).',
    429: 'The provider is rate-limiting requests. Try again shortly.',
}


def call(method, url, *, request_id_header='', **kwargs):
    host = (urlsplit(url).hostname or '').lower()
    if host not in ALLOWED_HOSTS or not url.startswith('https://'):
        raise GatewayError('host_not_allowed', 'Refused to contact an unknown payment API host.')
    kwargs.setdefault('timeout', TIMEOUT)
    kwargs['allow_redirects'] = False
    try:
        resp = requests.request(method, url, **kwargs)
    except requests.Timeout:
        raise GatewayError('timeout', 'The payment provider did not respond in time.')
    except requests.RequestException as exc:
        logger.warning('Payment gateway %s unreachable: %s', host, type(exc).__name__)
        raise GatewayError('unreachable', 'The payment provider could not be reached.')
    try:
        body = resp.json() if resp.content else {}
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {'_list': body}
    rid = resp.headers.get(request_id_header, '') if request_id_header else ''
    if resp.status_code >= 300:
        err = body.get('error')
        provider_code = (
            (err.get('code') or err.get('type') or '') if isinstance(err, dict)
            else (err if isinstance(err, str) else (body.get('code') or body.get('status') or ''))
        )
        msg = _STATUS_MESSAGES.get(resp.status_code, 'The payment provider refused the request.')
        if resp.status_code >= 500:
            msg = 'The payment provider experienced an internal error.'
        raise GatewayError(
            f'http_{resp.status_code}',
            msg,
            http_status=resp.status_code,
            provider_code=provider_code,
            request_id=rid,
        )
    return resp.status_code, body

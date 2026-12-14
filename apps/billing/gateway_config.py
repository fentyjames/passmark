"""Encrypted configuration & readiness manager for PassMark Online payment gateways."""
import os
import re

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.core import secrets_store
from .gateways import registry
from .gateways.base import GatewayError
from .models import PaymentGatewayConfig, PaymentGatewaySecret, PaymentWebhookEvent

MODES = ('sandbox', 'live')
SITE_KEY = '_site'
_TEXT_BAD = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
RETURN_SALT = 'passmark.billing.return'


def can_manage(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and (getattr(user, 'role', '') in ('superadmin', 'admin') or user.is_superuser)
    )


def can_manage_secrets(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and (getattr(user, 'role', '') == 'superadmin' or user.is_superuser)
    )


def _require_superadmin(user):
    if not can_manage_secrets(user):
        raise PermissionDenied('Only a superadmin can configure payment gateway credentials.')


def _row(key):
    try:
        row, _ = PaymentGatewayConfig.objects.get_or_create(provider=key)
    except DatabaseError:
        return PaymentGatewayConfig(provider=key)
    return row


def _opts(row, scope):
    return dict((row.options or {}).get(scope) or {})


def _env_name(key, mode, field):
    return f'PASSMARK_{key}_{mode}_{field}'.upper()


def _env_secret(key, mode, field):
    name = _env_name(key, mode, field)
    return (getattr(settings, name, '') or os.environ.get(name, '') or '').strip()


def _secret_row(key, mode, field):
    try:
        return PaymentGatewaySecret.objects.filter(provider=key, mode=mode, field=field).first()
    except DatabaseError:
        return None


def _decrypt(row):
    try:
        return secrets_store._fernet().decrypt(bytes(row.ciphertext)).decode()
    except (InvalidToken, TypeError, ValueError):
        return ''


def secret_status(key, mode, field):
    env = _env_secret(key, mode, field)
    if env:
        return {'set': True, 'source': 'env', 'hint': '', 'readable': True, 'env_var': _env_name(key, mode, field)}
    row = _secret_row(key, mode, field)
    if row is None:
        return {'set': False, 'source': 'none', 'hint': '', 'readable': True, 'env_var': _env_name(key, mode, field)}
    return {
        'set': True,
        'source': 'stored',
        'hint': row.hint,
        'readable': bool(_decrypt(row)),
        'updated_at': row.updated_at.isoformat() if row.updated_at else None,
        'env_var': _env_name(key, mode, field),
    }


def credentials(key, mode):
    gw = registry.get(key)
    row = _row(key)
    creds = _opts(row, 'common')
    if gw.has_modes:
        creds.update(_opts(row, mode))
    for f in gw.fields:
        if f.secret:
            env = _env_secret(key, mode, f.name)
            if env:
                creds[f.name] = env
            else:
                srow = _secret_row(key, mode, f.name)
                creds[f.name] = _decrypt(srow) if srow else ''
    return creds


def _clean_value(field, value, mode):
    if field.kind == 'multichoice':
        if value in (None, ''):
            return []
        if not isinstance(value, (list, tuple)):
            raise ValidationError(f'{field.label}: choose from the list.')
        bad = [v for v in value if v not in field.choices]
        if bad:
            raise ValidationError(f'{field.label}: {", ".join(map(str, bad))} is not supported.')
        return [c for c in field.choices if c in value]
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise ValidationError(f'{field.label}: enter text.')
    value = value.strip()
    if len(value) > field.max_length:
        raise ValidationError(f'{field.label}: at most {field.max_length} characters.')
    if _TEXT_BAD.search(value) or (field.kind != 'textarea' and ('\n' in value or '\r' in value)):
        raise ValidationError(f'{field.label}: remove control characters and line breaks.')
    if field.secret and value:
        if any(c.isspace() for c in value):
            raise ValidationError(f'{field.label}: a key cannot contain spaces.')
        if len(value) < secrets_store.MIN_LENGTH:
            raise ValidationError(f'{field.label}: secret is too short.')
    allowed = field.prefix.get(mode) if mode else None
    if value and allowed and not value.startswith(tuple(allowed)):
        raise ValidationError(f'{field.label}: {mode} value must start with {" or ".join(allowed)}.')
    if field.name == 'accounts' and value:
        from .gateways.manual import BankTransferGateway
        _, errors = BankTransferGateway.parse_accounts(value)
        if errors:
            raise ValidationError(' '.join(errors))
    return value


def _missing(key, mode):
    gw = registry.get(key)
    row = _row(key)
    common, mopts = _opts(row, 'common'), _opts(row, mode)
    missing = []
    for f in gw.fields:
        if not f.required:
            continue
        if f.secret:
            if not secret_status(key, mode, f.name)['set']:
                missing.append(f.label)
        elif not (common if (f.scope == 'common' or not gw.has_modes) else mopts).get(f.name):
            missing.append(f.label)
    return missing


def readiness(key, mode):
    gw = registry.get(key)
    if not gw.has_modes:
        mode = 'live'
    row = _row(key)
    test = (row.last_tests or {}).get(mode) or {}
    missing = _missing(key, mode)
    tested = bool(test.get('ok')) and not test.get('stale')
    if missing:
        state = 'not_configured'
    elif test and not test.get('ok') and not test.get('stale'):
        state = 'error'
    elif not tested:
        state = 'untested'
    else:
        state = 'operational'
    last_hook = None
    if gw.kind == 'online':
        try:
            ev = PaymentWebhookEvent.objects.filter(provider=key, mode=mode).order_by('-received_at').first()
        except DatabaseError:
            ev = None
        if ev:
            last_hook = {'at': ev.received_at.isoformat(), 'type': ev.event_type, 'outcome': ev.outcome}
    return {
        'mode': mode,
        'state': state,
        'missing': missing,
        'configured': not missing,
        'tested': tested,
        'last_test': test or None,
        'last_webhook': last_hook,
    }


def is_usable(key, mode) -> bool:
    return readiness(key, mode)['state'] == 'operational'


def offered_mode(key, *, superadmin=False):
    gw = registry.get(key)
    row = _row(key)
    if not gw.has_modes:
        return 'live' if row.enabled and is_usable(key, 'live') else None
    if row.enabled and row.mode == 'live' and is_usable(key, 'live'):
        return 'live'
    if superadmin and is_usable(key, 'sandbox'):
        return 'sandbox'
    return None


def currencies_for(key, mode):
    gw = registry.get(key)
    creds = _opts(_row(key), 'common')
    if gw.key == 'bank_transfer':
        return gw.currencies_for(creds)
    chosen = creds.get('currencies') or []
    if not chosen:
        chosen = list(gw.currencies)
    return [c for c in gw.currencies if c in chosen]


def public_methods(*, currency=None, superadmin=False):
    out = []
    for key, gw in registry.GATEWAYS.items():
        mode = offered_mode(key, superadmin=superadmin)
        if not mode:
            continue
        currencies = currencies_for(key, mode)
        if not currencies:
            continue
        if currency and currency.upper() not in currencies:
            continue
        item = {
            'key': key,
            'method': gw.method,
            'kind': gw.kind,
            'title': gw.public_title,
            'subtitle': gw.public_subtitle,
            'currencies': currencies,
            'mode': mode,
            'is_test': mode == 'sandbox',
        }
        if gw.kind == 'manual':
            item['details'] = gw.public_details(_opts(_row(key), 'common'))
        out.append(item)
    return out


def site_base_url(request=None, explicit=''):
    if explicit:
        return explicit.rstrip('/')
    base = _opts(_row(SITE_KEY), 'common').get('public_base_url', '')
    if base:
        return base.rstrip('/')
    env = (getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', '') or '').rstrip('/')
    if env:
        return env
    if request is not None:
        return request.build_absolute_uri('/').rstrip('/')
    return 'https://passmark.online'


def webhook_url(key, mode, request=None):
    return f'{site_base_url(request)}/api/v1/billing/webhooks/{key}/{mode}/'


def return_urls(order, request=None, base_url=''):
    token = signing.dumps(order.reference, salt=RETURN_SALT)
    base = f'{site_base_url(request, explicit=base_url)}/billing/return/{order.reference}/?t={token}'
    return base, base + '&cancel=1'


def check_return_token(reference, token) -> bool:
    try:
        return signing.loads(token or '', salt=RETURN_SALT, max_age=60 * 60 * 24 * 3) == reference
    except signing.BadSignature:
        return False


def describe_all(request=None):
    base = site_base_url(request)
    providers = []
    for key, gw in registry.GATEWAYS.items():
        row = _row(key)
        modes = MODES if gw.has_modes else ('live',)
        d = gw.describe()
        d.update({
            'enabled': row.enabled,
            'mode': row.mode if gw.has_modes else 'live',
            'common': _opts(row, 'common'),
            'values': {m: _opts(row, m) for m in modes} if gw.has_modes else {},
            'secrets': {m: {f.name: secret_status(key, m, f.name) for f in gw.fields if f.secret} for m in modes},
            'readiness': {m: readiness(key, m) for m in modes},
            'webhook_urls': {m: webhook_url(key, m, request) for m in modes} if gw.kind == 'online' else {},
            'offered_mode': offered_mode(key),
            'updated_at': row.updated_at.isoformat() if row.pk and row.updated_at else None,
        })
        providers.append(d)
    return {
        'providers': providers,
        'site': {
            'public_base_url': base,
            'stored': _opts(_row(SITE_KEY), 'common').get('public_base_url', ''),
        },
    }


@transaction.atomic
def save_site(actor, data, request=None):
    _require_superadmin(actor)
    from apps.core.outbound import validate_server_url
    raw = ((data or {}).get('public_base_url') or '').strip()
    url = validate_server_url(raw) if raw else ''
    row = _row(SITE_KEY)
    opts = dict(row.options or {})
    opts['common'] = {'public_base_url': url}
    row.options, row.updated_by = opts, actor
    row.save()
    return describe_all(request)['site']


@transaction.atomic
def save(actor, key, data, request=None):
    _require_superadmin(actor)
    gw = registry.get(key)
    row = PaymentGatewayConfig.objects.select_for_update().get_or_create(provider=key)[0]
    opts = {k: dict(v) for k, v in (row.options or {}).items() if isinstance(v, dict)}
    tests = {k: dict(v) for k, v in (row.last_tests or {}).items() if isinstance(v, dict)}
    changed_modes, secret_changes = set(), []
    modes = MODES if gw.has_modes else ('live',)

    def plain_fields(scope):
        return {
            f.name: f
            for f in gw.fields
            if not f.secret and ((f.scope == 'common' or not gw.has_modes) == (scope == 'common'))
        }

    for scope in ('common', *modes):
        incoming = data.get(scope)
        if incoming is None or (scope != 'common' and not gw.has_modes):
            continue
        if not isinstance(incoming, dict):
            raise ValidationError('Settings must be an object.')
        known = plain_fields(scope)
        unknown = set(incoming) - set(known)
        if unknown:
            raise ValidationError(f'Unknown setting: {", ".join(sorted(unknown))}.')
        cur = opts.setdefault(scope, {})
        for name, value in incoming.items():
            clean = _clean_value(known[name], value, scope if scope in MODES else None)
            if cur.get(name) != clean:
                cur[name] = clean
                changed_modes.update(modes if scope == 'common' else (scope,))

    secret_fields = {f.name: f for f in gw.fields if f.secret}
    for mode, values in (data.get('secrets') or {}).items():
        if mode not in modes or not isinstance(values, dict):
            raise ValidationError('Unknown mode for secret.')
        for name, value in values.items():
            if name not in secret_fields:
                raise ValidationError(f'Unknown secret: {name}.')
            if value in (None, ''):
                continue
            clean = _clean_value(secret_fields[name], value, mode)
            hint = clean[-4:] if len(clean) >= secrets_store.HINT_MIN_LENGTH else ''
            PaymentGatewaySecret.objects.update_or_create(
                provider=key,
                mode=mode,
                field=name,
                defaults={
                    'ciphertext': secrets_store._fernet().encrypt(clean.encode()),
                    'hint': hint,
                    'updated_by': actor,
                },
            )
            secret_changes.append(f'{mode}.{name} set')
            changed_modes.add(mode)

    for mode, names in (data.get('clear_secrets') or {}).items():
        if mode not in modes or not isinstance(names, (list, tuple)):
            raise ValidationError('Unknown mode for secret.')
        for name in names:
            if name in secret_fields:
                deleted, _ = PaymentGatewaySecret.objects.filter(provider=key, mode=mode, field=name).delete()
                if deleted:
                    secret_changes.append(f'{mode}.{name} cleared')
                    changed_modes.add(mode)

    for mode in changed_modes:
        if mode in tests:
            tests[mode]['stale'] = True

    if 'mode' in data and gw.has_modes:
        if data['mode'] not in MODES:
            raise ValidationError('Mode must be sandbox or live.')
        row.mode = data['mode']
    row.options, row.last_tests, row.updated_by = opts, tests, actor
    row.save()

    if 'enabled' in data:
        want = bool(data['enabled'])
        if want:
            mode = row.mode if gw.has_modes else 'live'
            if mode != 'live':
                raise ValidationError(f'Switch {gw.label} to Live mode before enabling public checkout.')
            r = readiness(key, mode)
            if r['state'] != 'operational':
                raise ValidationError(f'{gw.label} must pass its connection test before enabling.')
        row.enabled = want
        row.save(update_fields=['enabled', 'updated_at'])

    from apps.accounts.audit_chain import record_admin_action
    record_admin_action(
        actor,
        'BILLING_GATEWAY_CONFIG_CHANGED',
        'payment_gateway',
        key,
        after={'enabled': row.enabled, 'mode': row.mode, 'secrets': secret_changes},
        request=request,
    )
    return describe_all(request)


def run_test(actor, key, mode, request=None):
    _require_superadmin(actor)
    gw = registry.get(key)
    if not gw.has_modes:
        mode = 'live'
    if mode not in MODES:
        raise ValidationError('Mode must be sandbox or live.')
    missing = _missing(key, mode)
    if missing:
        result = {'ok': False, 'code': 'missing_credentials', 'message': 'Missing: ' + ', '.join(missing)}
    else:
        try:
            result = gw.test_connection(credentials(key, mode), mode)
            result.setdefault('ok', True)
        except GatewayError as exc:
            result = exc.as_dict()
        except Exception:
            result = {'ok': False, 'code': 'unexpected_error', 'message': 'Connection test crashed unexpectedly.'}
    result['at'] = timezone.now().isoformat()
    with transaction.atomic():
        row = PaymentGatewayConfig.objects.select_for_update().get_or_create(provider=key)[0]
        tests = dict(row.last_tests or {})
        tests[mode] = result
        row.last_tests = tests
        row.save(update_fields=['last_tests', 'updated_at'])
    from apps.accounts.audit_chain import record_admin_action
    record_admin_action(
        actor,
        'BILLING_GATEWAY_TESTED',
        'payment_gateway',
        key,
        after={'mode': mode, 'ok': result['ok'], 'code': result.get('code', '')},
        request=request,
    )
    return result

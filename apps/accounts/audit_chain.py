"""Tamper-evident audit trail for sensitive administrative actions.

Every row written through `record_admin_action()` takes the next `chain_seq`
and stores `prev_hash` (the previous chained row's hash) plus
`integrity_hash` = HMAC-SHA256 over its own canonical content. Editing any
hashed field, deleting a row from the middle, or re-ordering rows breaks
`verify_chain()`. Combined with AuditLog's append-only ORM guards this makes
the admin trail tamper-resistant: a database operator with raw SQL access can
still delete the newest rows (tail truncation), which a hash chain alone can
never detect — external anchoring of the head hash is the only fix for that.

The HMAC key is `settings.AUDIT_CHAIN_SECRET` if set, else `DATA_SECRET_KEY`;
rotating it invalidates verification of every older row.

The actor is snapshotted into `request_data['actor']` (id/email/role) and the
FK is deliberately *not* hashed: hard-deleting a user nulls `AuditLog.user`
(on_delete=SET_NULL), which must not look like tampering.
"""
import json

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from apps.core.keys import data_key
from .models import AuditLog

_SALT = 'passmark.accounts.audit_chain'
_MAX_RETRIES = 5


def client_ip(request):
    """Same rule as every other caller: apps.accounts.net.client_ip."""
    from .net import client_ip as _client_ip
    return _client_ip(request)


def _json_safe(value):
    """Round-trip through JSON so what we hash is exactly what the DB returns."""
    return json.loads(json.dumps(value or {}, default=str, sort_keys=True))


def _canonical(row):
    ip_field = AuditLog._meta.get_field('ip_address')
    ip = ip_field.to_python(row.ip_address) if row.ip_address else ''
    payload = {
        'seq': row.chain_seq,
        'prev': row.prev_hash,
        'id': str(row.id),
        'at': row.created_at.isoformat(),
        'action': row.action,
        'resource_type': row.resource_type,
        'resource_id': row.resource_id,
        'method': row.method,
        'path': row.path,
        'ip': str(ip or ''),
        'status_code': row.status_code,
        'request_data': row.request_data,
        'response_data': row.response_data,
    }
    return json.dumps(payload, sort_keys=True, separators=(',', ':'), default=str)


def compute_hash(row):
    secret = getattr(settings, 'AUDIT_CHAIN_SECRET', None) or data_key()
    return salted_hmac(_SALT, _canonical(row), secret=secret, algorithm='sha256').hexdigest()


def record_admin_action(actor, action, resource_type, resource_id='', *,
                        before=None, after=None, reason='', extra=None,
                        request=None, status_code=200):
    """Append one chained audit row and return it.

    `before`/`after` are dicts of the changed fields (already masked by the
    caller where sensitive). `extra` is merged into request_data.
    """
    data = {
        'actor': {
            'id': str(actor.id) if actor is not None else None,
            'email': getattr(actor, 'email', None),
            'role': getattr(actor, 'role', None),
        },
    }
    if before is not None:
        data['before'] = before
    if after is not None:
        data['after'] = after
    if reason:
        data['reason'] = str(reason)[:500]
    if extra:
        data.update(extra)
    data = _json_safe(data)

    for attempt in range(_MAX_RETRIES):
        try:
            with transaction.atomic():
                head = (AuditLog.objects.select_for_update()
                        .filter(chain_seq__isnull=False).order_by('-chain_seq').first())
                row = AuditLog(
                    user=actor if getattr(actor, 'pk', None) else None,
                    action=action,
                    resource_type=resource_type,
                    resource_id=str(resource_id or '')[:255],
                    method=getattr(request, 'method', '') or '',
                    path=(getattr(request, 'path', '') or '')[:500],
                    ip_address=client_ip(request),
                    user_agent=(request.META.get('HTTP_USER_AGENT', '')[:500] if request else ''),
                    status_code=status_code,
                    request_data=data,
                    response_data={},
                    created_at=timezone.now(),
                    chain_seq=(head.chain_seq + 1) if head else 1,
                    prev_hash=head.integrity_hash if head else '',
                )
                row.integrity_hash = compute_hash(row)
                row.save(force_insert=True)
                return row
        except IntegrityError:
            # Another writer took the same chain_seq; re-read the head and retry.
            if attempt == _MAX_RETRIES - 1:
                raise
    return None  # pragma: no cover


def verify_chain(limit=None):
    """Walk the chain in order and report the first break, if any.

    Returns {'ok', 'checked', 'head_seq', 'problems': [{'seq', 'id', 'issue'}]}.
    """
    qs = AuditLog.objects.filter(chain_seq__isnull=False).order_by('chain_seq')
    if limit:
        qs = qs[:limit]
    problems = []
    expected_seq = 1
    prev_hash = ''
    checked = 0
    head_seq = None
    for row in qs.iterator():
        checked += 1
        head_seq = row.chain_seq
        if row.chain_seq != expected_seq:
            problems.append({'seq': row.chain_seq, 'id': str(row.id),
                             'issue': f'gap: expected seq {expected_seq}'})
        if row.prev_hash != prev_hash:
            problems.append({'seq': row.chain_seq, 'id': str(row.id), 'issue': 'prev_hash mismatch'})
        if not constant_time_compare(row.integrity_hash, compute_hash(row)):
            problems.append({'seq': row.chain_seq, 'id': str(row.id), 'issue': 'content hash mismatch'})
        expected_seq = row.chain_seq + 1
        prev_hash = row.integrity_hash
    return {'ok': not problems, 'checked': checked, 'head_seq': head_seq, 'problems': problems[:50]}

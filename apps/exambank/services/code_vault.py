"""Encrypted copies of stock voucher codes, so unsold cards can be printed later.

Codes are matched and redeemed by hash only (``access_codes.code_hash``). A
code created as unsold stock (``sale_status='unsold'``) also keeps a
Fernet-encrypted copy in ``ExamAccessCode.code_ciphertext``, encrypted with the
same MultiFernet keys as runtime secrets (``CONFIG_ENCRYPTION_KEY``, see
``apps.core.secrets_store``). Rules kept here:

* the plain code leaves this module only through ``reveal_for_print`` and goes
  straight into a printed card; it is never serialized, logged or audited;
* the copy is wiped (``forget``) when the code is revoked or used up, after
  which it can no longer be reprinted;
* codes created before this feature, or complimentary codes, have no copy
  and cannot be reprinted (they were shown once on creation).
"""
import logging

from cryptography.fernet import InvalidToken

from apps.core import secrets_store

logger = logging.getLogger(__name__)


def seal(plain: str) -> str:
    return secrets_store._fernet().encrypt(str(plain).encode()).decode()


def open_sealed(token: str) -> str:
    """The plain code, or '' when absent or unreadable (key changed)."""
    if not token:
        return ''
    try:
        return secrets_store._fernet().decrypt(token.encode()).decode()
    except (InvalidToken, TypeError, ValueError):
        logger.warning('A stock voucher code cannot be decrypted (encryption key changed?)')
        return ''


def is_reprintable(code) -> bool:
    return bool(getattr(code, 'code_ciphertext', ''))


def reveal_for_print(codes):
    """-> ({pk: display code}, [rows skipped]) for rows whose copy decrypts and
    still matches the stored hash."""
    from . import access_codes
    plains, skipped = {}, []
    for row in codes:
        plain = open_sealed(row.code_ciphertext)
        norm = access_codes.normalise(plain) if plain else ''
        if norm and access_codes.code_hash(norm) == row.code_hash:
            plains[row.pk] = access_codes.display(norm)
        else:
            skipped.append(row)
    return plains, skipped


def forget(code_pk):
    from ..models import ExamAccessCode
    ExamAccessCode.objects.filter(pk=code_pk).exclude(code_ciphertext='').update(code_ciphertext='')


def reencrypt_all():
    """Re-encrypt every stored stock copy with the current primary key
    (run by ``manage.py reencrypt_config_secrets``). -> (done, unreadable)."""
    from ..models import ExamAccessCode
    f = secrets_store._fernet()
    done = bad = 0
    for pk, token in ExamAccessCode.objects.exclude(code_ciphertext='').values_list('pk', 'code_ciphertext'):
        try:
            new = f.rotate(token.encode()).decode()
        except (InvalidToken, TypeError, ValueError):
            bad += 1
            continue
        ExamAccessCode.objects.filter(pk=pk).update(code_ciphertext=new)
        done += 1
    return done, bad

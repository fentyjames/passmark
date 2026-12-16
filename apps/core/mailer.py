"""Outgoing email with the System configuration overrides applied.

`get_connection()` / `from_email()` / `is_enabled()` are what code that sends
mail should use instead of reading EMAIL_* settings directly, so a super
admin's SMTP settings (runtime_config section `email`) and the encrypted SMTP
password (secrets_store `email.password`) take effect without a restart.
With no overrides saved this is exactly Django's default connection
(locmem in tests, whatever EMAIL_BACKEND the .env names otherwise).
"""
import smtplib
import socket

from django.conf import settings
from django.core import mail

from . import runtime_config, secrets_store


def _overridden():
    return (bool(runtime_config._stored('email'))
            or secrets_store.status('email.password')['source'] == 'stored')


def backend_path():
    cfg = runtime_config.email()
    return runtime_config.EMAIL_BACKENDS.get(cfg['backend'], settings.EMAIL_BACKEND)


def is_enabled():
    return 'dummy' not in backend_path().lower()


def from_email():
    return runtime_config.email()['from_email']


def get_connection(fail_silently=False):
    if not _overridden():
        return mail.get_connection(fail_silently=fail_silently)
    cfg = runtime_config.email()
    path = backend_path()
    if path != runtime_config.EMAIL_BACKENDS['smtp']:
        return mail.get_connection(path, fail_silently=fail_silently)
    return mail.get_connection(
        path, fail_silently=fail_silently, host=cfg['host'], port=cfg['port'],
        username=cfg['username'], password=secrets_store.get_secret('email.password'),
        use_tls=cfg['use_tls'], use_ssl=cfg['use_ssl'], timeout=cfg['timeout'])


def send(subject, body, recipients, *, fail_silently=True):
    """send_mail() through the configured connection. Returns the count sent."""
    recipients = [r for r in recipients if not str(r).lower().endswith('@pin.invalid')]
    if not recipients:
        return 0
    return mail.send_mail(subject, body, from_email(), recipients,
                          fail_silently=fail_silently, connection=get_connection(fail_silently))


def send_with_attachments(subject, body, recipients, attachments=(), *, html=None, fail_silently=False):
    """Like send(), with ``attachments`` as (filename, bytes, mimetype) tuples.
    ``html`` adds an HTML alternative; ``body`` stays the plain-text part."""
    recipients = [r for r in recipients if not str(r).lower().endswith('@pin.invalid')]
    if not recipients:
        return 0
    msg = mail.EmailMultiAlternatives(subject, body, from_email(), recipients,
                                      connection=get_connection(fail_silently))
    if html:
        msg.attach_alternative(html, 'text/html')
    for name, content, mimetype in attachments:
        msg.attach(name, content, mimetype)
    return msg.send(fail_silently=fail_silently)


def error_code(exc):
    """A short, secret-free code for a failed send. SMTP server replies can
    echo the user name, so the exception text itself is never shown."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return 'auth_failed'
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return 'recipient_refused'
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return 'sender_refused'
    if isinstance(exc, smtplib.SMTPConnectError):
        return 'connect_failed'
    if isinstance(exc, smtplib.SMTPResponseException):
        return 'rejected'
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return 'timeout'
    if isinstance(exc, (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected,
                        ConnectionError, socket.gaierror, OSError)):
        return 'connect_failed'
    return 'failed'

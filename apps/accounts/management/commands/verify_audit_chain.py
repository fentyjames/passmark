"""Verify the tamper-evident admin audit chain (apps/accounts/audit_chain.py).

Exit code 1 when any row was altered, removed from the middle, or re-ordered,
so it can run from cron / a monitoring check on the LAN server.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.audit_chain import verify_chain


class Command(BaseCommand):
    help = 'Verify the integrity of the hash-chained administrative audit log.'

    def handle(self, *args, **options):
        result = verify_chain()
        if result['ok']:
            self.stdout.write(self.style.SUCCESS(
                f"Audit chain intact: {result['checked']} row(s), head seq {result['head_seq']}."))
            return
        for p in result['problems']:
            self.stderr.write(f"seq {p['seq']} ({p['id']}): {p['issue']}")
        raise CommandError(f"Audit chain BROKEN: {len(result['problems'])} problem(s) "
                           f"in {result['checked']} row(s).")

"""Repair missing ExamAccessGrant records for paid PassMark Online ExamOrders."""
from django.core.management.base import BaseCommand

from apps.billing import services as billing_services
from apps.billing.models import ExamOrder


class Command(BaseCommand):
    help = 'Create missing exam-access grants for paid PassMark Online exam orders.'

    def handle(self, *args, **options):
        made = 0
        for order in ExamOrder.objects.filter(status=ExamOrder.STATUS_PAID, grant__isnull=True):
            try:
                grant = billing_services.fulfill_paid_order(order, transaction_id=order.provider_transaction_id)
                made += int(grant is not None)
            except Exception as exc:
                self.stderr.write(f'{order.reference}: {type(exc).__name__}')
        self.stdout.write(f'Grants created: {made}')

"""Voucher vendors: outlets and agents that sell PassMark Online codes.

Admin API (``/api/v1/billing/vendors/``): admins and superadmins list them
(to assign stock and record sales); platform staff add, edit and remove them.
Public API (``/api/v1/billing/vendors/public/``): active vendors marked
``show_publicly``, with only what a buyer needs (no contact person ID, notes or
commission).
"""
import re
from datetime import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import IsAdminOrAbove, IsPlatformStaff

from .models import CodeVendor, VendorRemittance

PAYMENT_METHODS = ('cash', 'orange_money', 'afrimoney', 'bank_transfer', 'pos')
LOGO_MAX_BYTES = 2 * 1024 * 1024
LOGO_SIZE = 256        # short side: logos fill (cover) square frames, so this keeps them sharp
LOGO_MAX_SIDE = 768    # long side cap for very wide / tall pictures
LOGO_FORMATS = {'JPEG', 'PNG', 'WEBP'}


def logo_url(vendor):
    try:
        return vendor.logo.url if vendor.logo else None
    except ValueError:
        return None


def save_logo(vendor, upload):
    """Validate an uploaded logo and store a fresh WebP copy (short side up to 256 px).

    Pillow must decode it as JPEG / PNG / WEBP (SVG and anything renamed is
    refused); re-encoding drops metadata and anything hidden in the file.
    """
    import io
    import uuid as _uuid

    from django.core.exceptions import ValidationError
    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps

    if not upload:
        raise ValidationError('Choose a picture.')
    if (getattr(upload, 'size', 0) or 0) > LOGO_MAX_BYTES:
        raise ValidationError('The logo must be 2 MB or smaller.')
    data = upload.read()
    try:
        Image.open(io.BytesIO(data)).verify()
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or '').upper()
        img = ImageOps.exif_transpose(img)
    except Exception:
        raise ValidationError('This file is not a readable picture.')
    if fmt not in LOGO_FORMATS:
        raise ValidationError('Use a JPEG, PNG or WEBP picture.')
    img = img.convert('RGBA')
    w, h = img.size
    scale = min(1.0, LOGO_SIZE / min(w, h), LOGO_MAX_SIDE / max(w, h))
    if scale < 1.0:
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, 'WEBP', quality=85, method=4)
    old = vendor.logo.name if vendor.logo else ''
    vendor.logo.save(f'{vendor.pk}-{_uuid.uuid4().hex[:8]}.webp', ContentFile(out.getvalue()), save=False)
    vendor.save(update_fields=['logo', 'updated_at'])
    if old:
        vendor.logo.storage.delete(old)
    return vendor


def remove_logo(vendor):
    if vendor.logo:
        name = vendor.logo.name
        vendor.logo = ''
        vendor.save(update_fields=['logo', 'updated_at'])
        vendor.logo.storage.delete(name)
    return vendor
PHONE_RE = re.compile(r'^\+?[0-9 ()\-]{6,20}$')
AUDIT_FIELDS = ('name', 'vendor_type', 'contact_person', 'phone', 'email', 'address', 'city',
                'region', 'country', 'commission_percent', 'is_active', 'show_publicly')


class CodeVendorSerializer(serializers.ModelSerializer):
    codes_in_stock = serializers.IntegerField(read_only=True, default=0)
    codes_sold = serializers.IntegerField(read_only=True, default=0)
    accounts = serializers.SerializerMethodField()
    logo_url = serializers.SerializerMethodField()
    account_emails = serializers.ListField(child=serializers.EmailField(), write_only=True, required=False)

    class Meta:
        model = CodeVendor
        fields = [
            'id', 'name', 'vendor_type', 'contact_person', 'phone', 'alt_phone', 'whatsapp', 'email',
            'address', 'city', 'region', 'country', 'landmark', 'opening_hours', 'payment_methods',
            'business_reg_number', 'id_document_number', 'commission_percent', 'notes',
            'is_active', 'show_publicly', 'codes_in_stock', 'codes_sold', 'created_at', 'updated_at',
            'accounts', 'account_emails', 'logo_url',
        ]
        read_only_fields = ['id', 'codes_in_stock', 'codes_sold', 'created_at', 'updated_at']

    def get_logo_url(self, obj):
        return logo_url(obj)

    def get_accounts(self, obj):
        return [{'id': str(u.pk), 'email': u.email, 'name': u.get_full_name(), 'is_active': u.is_active}
                for u in obj.users.all().order_by('email')]

    def validate_account_emails(self, emails):
        """Each must be an existing sales-role account."""
        users, missing = [], []
        User = get_user_model()
        for e in dict.fromkeys(x.strip().lower() for x in emails if x.strip()):
            u = User.objects.filter(email__iexact=e, role='sales').first()
            (users.append(u) if u else missing.append(e))
        if missing:
            raise serializers.ValidationError(
                f'No sales account with email {missing[0]}. Create it under Users with the Sales role first.')
        return users

    def create(self, validated):
        users = validated.pop('account_emails', None)
        v = super().create(validated)
        if users is not None:
            v.users.set(users)
        return v

    def update(self, instance, validated):
        users = validated.pop('account_emails', None)
        v = super().update(instance, validated)
        if users is not None:
            v.users.set(users)
        return v

    def _phone(self, v, required=False):
        v = (v or '').strip()
        if not v:
            if required:
                raise serializers.ValidationError('Enter a phone number.')
            return ''
        if not PHONE_RE.match(v):
            raise serializers.ValidationError('Enter a valid phone number, e.g. +232 76 123456.')
        return v

    def validate_phone(self, v):
        return self._phone(v, required=True)

    def validate_alt_phone(self, v):
        return self._phone(v)

    def validate_whatsapp(self, v):
        return self._phone(v)

    def validate_name(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Enter the vendor name.')
        return v

    def validate_contact_person(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Enter the contact person.')
        return v

    def validate_address(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Enter the address.')
        return v

    def validate_country(self, v):
        return (v or 'SL').strip().upper()[:8]

    def validate_commission_percent(self, v):
        if v is not None and (v < 0 or v > 100):
            raise serializers.ValidationError('Commission must be between 0 and 100%.')
        return v

    def validate_payment_methods(self, v):
        if not isinstance(v, list):
            raise serializers.ValidationError('Expected a list.')
        bad = [m for m in v if m not in PAYMENT_METHODS]
        if bad:
            raise serializers.ValidationError(f'Unknown payment method: {bad[0]}')
        return list(dict.fromkeys(v))


def _snapshot(v):
    out = {f: str(getattr(v, f)) for f in AUDIT_FIELDS}
    if v.pk:
        out['accounts'] = sorted(str(pk) for pk in v.users.values_list('pk', flat=True))
    return out


def _money(d):
    return f'{(d or Decimal("0")):.2f}'


def _parse_day(raw):
    raw = (raw or '').strip()
    if not raw:
        return None
    return datetime.strptime(raw, '%Y-%m-%d').date()


def statement(vendor, date_from=None, date_to=None):
    """Money position of a vendor, per currency.

    *All time*: sold value, commission (saved on each sale at the rate of the day),
    net owed to PassMark Online, remitted (non-voided), and balance still owed.
    *Period* (``date_from``/``date_to`` on ``sold_at`` / ``received_at``): the
    same sales and remittance figures for the chosen dates only.
    """
    from apps.exambank.models import ExamAccessCode
    pct = vendor.commission_percent or Decimal('0')
    sold = ExamAccessCode.objects.filter(vendor=vendor, sale_status=ExamAccessCode.SALE_SOLD,
                                         revoked_at__isnull=True)
    rem = VendorRemittance.objects.filter(vendor=vendor, voided_at__isnull=True)

    def figures(sold_qs, rem_qs):
        by = {}
        for r in (sold_qs.exclude(sale_price__isnull=True).order_by().values('sale_currency')
                  .annotate(n=Count('id'), used=Count('id', filter=Q(redemptions__gt=0)),
                            gross=Sum('sale_price'), commission=Sum('commission_amount'))):
            cur = r['sale_currency'] or 'SLE'
            gross = r['gross'] or Decimal('0')
            # Each sale's own saved commission (rate on the day it was sold).
            commission = r['commission'] or Decimal('0')
            by[cur] = {'currency': cur, 'sold': r['n'], 'used': r['used'], 'gross': gross,
                       'commission': commission, 'net_due': gross - commission, 'remitted': Decimal('0')}
        for r in rem_qs.order_by().values('currency').annotate(total=Sum('amount')):
            g = by.setdefault(r['currency'], {'currency': r['currency'], 'sold': 0, 'used': 0,
                                              'gross': Decimal('0'), 'commission': Decimal('0'),
                                              'net_due': Decimal('0'), 'remitted': Decimal('0')})
            g['remitted'] = r['total'] or Decimal('0')
        out = []
        for cur in sorted(by):
            g = by[cur]
            out.append({'currency': cur, 'sold': g['sold'], 'used': g['used'], 'gross': _money(g['gross']),
                        'commission': _money(g['commission']), 'net_due': _money(g['net_due']),
                        'remitted': _money(g['remitted']),
                        'balance': _money(g['net_due'] - g['remitted'])})
        return out

    period_sold, period_rem = sold, rem
    if date_from:
        period_sold = period_sold.filter(sold_at__date__gte=date_from)
        period_rem = period_rem.filter(received_at__date__gte=date_from)
    if date_to:
        period_sold = period_sold.filter(sold_at__date__lte=date_to)
        period_rem = period_rem.filter(received_at__date__lte=date_to)
    stock = ExamAccessCode.objects.filter(vendor=vendor, sale_status=ExamAccessCode.SALE_UNSOLD,
                                          revoked_at__isnull=True).count()
    return {
        'vendor': {'id': str(vendor.pk), 'name': vendor.name,
                   'commission_percent': _money(pct)},
        'in_stock': stock,
        'all_time': figures(sold, rem),
        'period': figures(period_sold, period_rem) if (date_from or date_to) else None,
    }


class RemittanceSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = VendorRemittance
        fields = ['id', 'amount', 'currency', 'method', 'reference', 'note', 'received_at',
                  'recorded_by_name', 'voided_at', 'void_reason', 'created_at']
        read_only_fields = ['id', 'recorded_by_name', 'voided_at', 'void_reason', 'created_at']

    def get_recorded_by_name(self, obj):
        u = obj.recorded_by
        return (u.get_full_name() or u.email) if u else None

    def validate_amount(self, v):
        if v is None or v <= 0:
            raise serializers.ValidationError('Enter an amount above zero.')
        return v

    def validate_currency(self, v):
        v = (v or 'SLE').strip().upper()
        if v not in ('SLE', 'NGN', 'GHS', 'USD', 'GBP', 'EUR'):
            raise serializers.ValidationError('Unsupported currency.')
        return v


class CodeVendorViewSet(viewsets.ModelViewSet):
    serializer_class = CodeVendorSerializer
    pagination_class = None

    def get_permissions(self):
        if self.action in ('list', 'retrieve', 'statement') or (
                self.action == 'remittances' and self.request.method == 'GET'):
            return [permissions.IsAuthenticated(), IsAdminOrAbove()]
        return [permissions.IsAuthenticated(), IsPlatformStaff()]

    def get_queryset(self):
        qs = CodeVendor.objects.prefetch_related('users').annotate(
            codes_in_stock=Count('access_codes', filter=Q(access_codes__sale_status='unsold',
                                                          access_codes__revoked_at__isnull=True)),
            codes_sold=Count('access_codes', filter=Q(access_codes__sale_status='sold')),
        ).order_by('name')
        p = self.request.query_params
        if p.get('active') in ('1', 'true'):
            qs = qs.filter(is_active=True)
        q = (p.get('q') or '').strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(contact_person__icontains=q) | Q(phone__icontains=q)
                           | Q(city__icontains=q) | Q(region__icontains=q) | Q(email__icontains=q))
        return qs

    def perform_create(self, serializer):
        v = serializer.save(created_by=self.request.user)
        record_admin_action(self.request.user, 'BILLING_VENDOR_CREATE', 'code_vendor', str(v.pk),
                            after=_snapshot(v), request=self.request)

    def perform_update(self, serializer):
        before = _snapshot(serializer.instance)
        v = serializer.save()
        record_admin_action(self.request.user, 'BILLING_VENDOR_UPDATE', 'code_vendor', str(v.pk),
                            before=before, after=_snapshot(v), request=self.request)

    @action(detail=True, methods=['post', 'delete'])
    def logo(self, request, pk=None):
        """POST (multipart ``logo``): upload / replace the logo. DELETE: remove it."""
        from django.core.exceptions import ValidationError as DjangoValidationError
        vendor = self.get_object()
        if request.method == 'DELETE':
            remove_logo(vendor)
            record_admin_action(request.user, 'BILLING_VENDOR_LOGO_REMOVE', 'code_vendor', str(vendor.pk),
                                request=request)
            return Response({'logo_url': None})
        try:
            save_logo(vendor, request.FILES.get('logo'))
        except DjangoValidationError as exc:
            return Response({'detail': ' '.join(exc.messages), 'error_type': 'validation_error',
                             'status_code': 400, 'errors': {'logo': exc.messages}}, status=400)
        record_admin_action(request.user, 'BILLING_VENDOR_LOGO_UPLOAD', 'code_vendor', str(vendor.pk),
                            after={'logo': vendor.logo.name}, request=request)
        return Response({'logo_url': logo_url(vendor)})

    @action(detail=True, methods=['get'])
    def statement(self, request, pk=None):
        """GET vendors/<id>/statement/?from=YYYY-MM-DD&to=YYYY-MM-DD"""
        vendor = self.get_object()
        try:
            d_from, d_to = _parse_day(request.query_params.get('from')), _parse_day(request.query_params.get('to'))
        except ValueError:
            return Response({'detail': 'Dates must be YYYY-MM-DD.', 'error_type': 'invalid_date',
                             'status_code': 400}, status=400)
        return Response(statement(vendor, d_from, d_to))

    @action(detail=True, methods=['get', 'post'])
    def remittances(self, request, pk=None):
        """GET: remittance history. POST (platform staff): record money received from the vendor."""
        vendor = self.get_object()
        if request.method == 'GET':
            rows = vendor.remittances.select_related('recorded_by').all()[:500]
            return Response({'results': RemittanceSerializer(rows, many=True).data})
        ser = RemittanceSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        row = ser.save(vendor=vendor, recorded_by=request.user)
        record_admin_action(request.user, 'BILLING_VENDOR_REMITTANCE', 'vendor_remittance', str(row.pk),
                            after={'vendor': str(vendor.pk), 'amount': str(row.amount), 'currency': row.currency,
                                   'method': row.method, 'reference': row.reference},
                            request=request)
        return Response(RemittanceSerializer(row).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path=r'remittances/(?P<rid>[0-9a-f-]{36})/void')
    def void_remittance(self, request, pk=None, rid=None):
        vendor = self.get_object()
        reason = str(request.data.get('reason') or '').strip()
        if not reason:
            return Response({'detail': 'Give a reason for voiding this payment.', 'error_type': 'reason_required',
                             'status_code': 400, 'errors': {'reason': ['Required.']}}, status=400)
        with transaction.atomic():
            row = VendorRemittance.objects.select_for_update().filter(pk=rid, vendor=vendor).first()
            if row is None:
                return Response({'detail': 'Not found.', 'error_type': 'not_found', 'status_code': 404}, status=404)
            if row.voided_at:
                return Response({'detail': 'Already voided.', 'error_type': 'already_voided',
                                 'status_code': 409}, status=409)
            row.voided_at, row.voided_by, row.void_reason = timezone.now(), request.user, reason[:300]
            row.save(update_fields=['voided_at', 'voided_by', 'void_reason'])
        record_admin_action(request.user, 'BILLING_VENDOR_REMITTANCE_VOID', 'vendor_remittance', str(row.pk),
                            reason=reason, request=request,
                            extra={'vendor': str(vendor.pk), 'amount': str(row.amount), 'currency': row.currency})
        return Response(RemittanceSerializer(row).data)

    def perform_destroy(self, instance):
        before = _snapshot(instance)
        pk = str(instance.pk)
        # Codes keep their sales history; the FK is SET_NULL. A vendor with
        # sales is better deactivated, so refuse that here.
        if instance.access_codes.filter(sale_status='sold').exists() or instance.remittances.exists():
            raise serializers.ValidationError(
                {'detail': 'This vendor has sales on record. Deactivate it instead of deleting it.'})
        logo_name = instance.logo.name if instance.logo else ''
        instance.delete()
        if logo_name:
            CodeVendor._meta.get_field('logo').storage.delete(logo_name)
        record_admin_action(self.request.user, 'BILLING_VENDOR_DELETE', 'code_vendor', pk,
                            before=before, request=self.request)


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def public_vendors(request):
    """Where to buy voucher codes: active, public vendors only."""
    qs = CodeVendor.objects.filter(is_active=True, show_publicly=True).order_by('country', 'region', 'city', 'name')
    country = (request.query_params.get('country') or '').strip().upper()
    if country:
        qs = qs.filter(country=country)
    q = (request.query_params.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(city__icontains=q) | Q(region__icontains=q)
                       | Q(address__icontains=q))
    out = [public_payload(v) for v in qs[:500]]
    return Response({'results': out, 'count': len(out)})


def public_payload(v):
    """What a buyer may see about a vendor (public page, home marquee)."""
    return {
        'id': str(v.pk), 'name': v.name, 'vendor_type': v.vendor_type, 'logo_url': logo_url(v),
        'vendor_type_label': str(v.get_vendor_type_display()),
        'phone': v.phone, 'alt_phone': v.alt_phone, 'whatsapp': v.whatsapp, 'email': v.email,
        'address': v.address, 'city': v.city, 'region': v.region, 'country': v.country,
        'landmark': v.landmark, 'opening_hours': v.opening_hours, 'payment_methods': v.payment_methods,
    }


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def my_vendor(request):
    """A vendor's own sales account: its vendor(s) and their statements."""
    vendors = CodeVendor.objects.filter(users=request.user, is_active=True).order_by('name')
    try:
        d_from, d_to = _parse_day(request.query_params.get('from')), _parse_day(request.query_params.get('to'))
    except ValueError:
        d_from = d_to = None
    out = []
    for v in vendors:
        st = statement(v, d_from, d_to)
        st['remittances'] = RemittanceSerializer(
            v.remittances.filter(voided_at__isnull=True).select_related('recorded_by')[:50], many=True).data
        out.append(st)
    return Response({'results': out})

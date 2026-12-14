"""Homepage contact box (/admin-tools/contact-box/, templates/index.html)."""
import pytest
from django.core.cache import cache
from django.test import Client

from apps.accounts.models import AuditLog
from apps.core import contact_box as cb
from apps.core.models import ContactBoxConfig

pytestmark = pytest.mark.django_db
URL = '/admin-tools/contact-box/'


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def superadmin(django_user_model):
    return django_user_model.objects.create_user(email='sa@example.com', password='pw-123456A!',
                                                 role='superadmin', status='active')


@pytest.fixture
def sa_client(client, superadmin):
    client.force_login(superadmin)
    return client


def _post(c, **data):
    base = {'enabled': 'on', 'title': 'Contact us'}
    base.update(data)
    return c.post(URL, base)


def test_signed_out_redirects_to_login(client):
    r = client.get(URL)
    assert r.status_code == 302 and '/login/' in r['Location']


def test_admin_is_refused(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(
        email='ad@example.com', password='pw-123456A!', role='admin', status='active'))
    assert client.get(URL).status_code == 403
    assert client.post(URL, {'phone_1': '+232 76 000 000'}).status_code == 403
    assert not ContactBoxConfig.objects.exists()


def test_superadmin_saves_and_homepage_shows_box(sa_client, client):
    r = _post(sa_client, phone_1_label='Office', phone_1='+232 76 123 456', phone_2='077-555-000',
              email_1='info@example.org', email_2_label='Support', email_2='help@example.org',
              other_1_label='Office hours', other_1='Mon to Fri, 9 to 5', intro='We are here to help.')
    assert r.status_code == 302 and r['Location'].endswith('?saved=1')
    cfg = ContactBoxConfig.get_solo()
    assert cfg.phone_1 == '+232 76 123 456' and cfg.email_2 == 'help@example.org'
    assert AuditLog.objects.filter(action='CONTACT_BOX_SETTINGS').exists()

    html = client.get('/').content.decode()
    assert 'id="contactBox"' in html and 'id="contactBoxClose"' in html
    assert 'href="tel:+23276123456"' in html and 'href="tel:077555000"' in html
    assert 'href="mailto:info@example.org"' in html and 'help@example.org' in html
    assert 'Mon to Fri, 9 to 5' in html and 'We are here to help.' in html
    assert f'data-version="{int(cfg.updated_at.timestamp())}"' in html


def test_no_box_when_empty_or_disabled(sa_client, client):
    assert 'id="contactBox"' not in client.get('/').content.decode()  # nothing configured
    _post(sa_client, phone_1='+232 76 123 456', enabled='')
    assert 'id="contactBox"' not in client.get('/').content.decode()  # switched off
    _post(sa_client, phone_1='+232 76 123 456')
    assert 'id="contactBox"' in client.get('/').content.decode()  # cache cleared on save


@pytest.mark.parametrize('field,value', [
    ('phone_1', 'call me'), ('phone_2', '+1'), ('email_1', 'not-an-email'), ('other_1', 'x' * 201),
])
def test_invalid_entries_are_refused(sa_client, field, value):
    r = _post(sa_client, **{field: value})
    assert r.status_code == 400
    assert f'id="cb-{field}-error"' in r.content.decode()
    assert getattr(ContactBoxConfig.get_solo(), field) == ''


def test_values_are_escaped_on_homepage(sa_client, client):
    _post(sa_client, other_1='<script>alert(1)</script>', title='<b>Hi</b>')
    html = client.get('/').content.decode()
    assert '<script>alert(1)</script>' not in html and '&lt;script&gt;' in html
    assert '<b>Hi</b>' not in html


def test_tel_href_keeps_plus_and_digits():
    assert cb.tel_href(' +232 (76) 12-34 ') == '+232761234'
    assert cb.tel_href('076 123') == '076123'


def _box_html(html):
    start = html.index('id="contactBox"')
    return html[start:html.index('</aside>', start)]


def _footer_html(html):
    return html[html.index('<footer>'):html.index('</footer>')]


def test_address_only_in_footer_with_everything_grouped(sa_client, client):
    _post(sa_client, phone_1='+232 76 123 456', email_1='info@example.org', other_1_label='Office hours',
          other_1='Mon to Fri', address='12 Siaka Stevens Street\n\n  Freetown  \nSierra Leone')
    assert ContactBoxConfig.get_solo().address == '12 Siaka Stevens Street\nFreetown\nSierra Leone'
    html = client.get('/').content.decode()
    box, footer = _box_html(html), _footer_html(html)
    assert 'Siaka Stevens' not in box and 'Freetown' not in box
    assert '+232 76 123 456' in box
    assert 'id="footer-contact-title"' in footer
    assert '12 Siaka Stevens Street<br>Freetown<br>Sierra Leone' in footer
    for value in ('href="tel:+23276123456"', 'href="mailto:info@example.org"', 'Mon to Fri'):
        assert value in footer
    # other public pages carry the same footer block
    assert 'Siaka Stevens' in _footer_html(Client().get('/exams/free/').content.decode())


def test_footer_stays_when_box_switched_off(sa_client, client):
    _post(sa_client, phone_1='+232 76 123 456', address='Freetown', enabled='')
    html = client.get('/').content.decode()
    assert 'id="contactBox"' not in html
    assert 'Freetown' in _footer_html(html) and '+232 76 123 456' in _footer_html(html)


def test_address_alone_gives_footer_but_no_box(sa_client, client):
    _post(sa_client, address='Freetown')
    html = client.get('/').content.decode()
    assert 'id="contactBox"' not in html and 'Freetown' in _footer_html(html)


def test_no_footer_block_when_nothing_set(client):
    assert 'footer-contact' not in _footer_html(client.get('/').content.decode())


def test_address_line_limit(sa_client):
    r = _post(sa_client, address='a\nb\nc\nd\ne')
    assert r.status_code == 400 and 'id="cb-address-error"' in r.content.decode()

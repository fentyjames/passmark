"""Client IP, user-agent labels and geolocation for login sessions."""
from django.test import RequestFactory, override_settings

from apps.accounts import geo, ua
from apps.accounts.net import client_ip

rf = RequestFactory()


def req(remote='10.0.0.5', xff=None):
    meta = {'REMOTE_ADDR': remote}
    if xff is not None:
        meta['HTTP_X_FORWARDED_FOR'] = xff
    return rf.get('/', **meta)


class TestClientIp:
    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_no_trusted_proxy_ignores_forwarded_for(self):
        assert client_ip(req(xff='1.2.3.4')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_one_proxy_takes_rightmost_hop(self):
        # a client can prepend anything; nginx appends the real peer last
        assert client_ip(req(xff='6.6.6.6, 41.77.1.2')) == '41.77.1.2'

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_garbage_forwarded_for_falls_back(self):
        assert client_ip(req(xff='not-an-ip')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_chain_shorter_than_proxy_count_falls_back(self):
        assert client_ip(req(xff='41.77.1.2')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_missing_header_uses_remote_addr(self):
        assert client_ip(req()) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_ipv4_mapped_remote_is_normalised(self):
        assert client_ip(req(remote='::ffff:41.77.1.2')) == '41.77.1.2'

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_ipv4_mapped_forwarded_hop_is_normalised(self):
        assert client_ip(req(xff='6.6.6.6, ::ffff:41.77.1.2')) == '41.77.1.2'

    def test_none_request(self):
        assert client_ip(None) is None

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_audit_chain_uses_the_same_rule(self):
        from apps.accounts.audit_chain import client_ip as audit_ip
        assert audit_ip(req(xff='1.2.3.4')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_middlewares_use_the_same_rule(self):
        from apps.accounts.middleware import OfflineContextMiddleware, RateLimitMiddleware
        r = req(xff='1.2.3.4')
        assert OfflineContextMiddleware(lambda r: None).get_client_ip(r) == '10.0.0.5'
        assert RateLimitMiddleware(lambda r: None).get_client_ip(r) == '10.0.0.5'


ANDROID_CHROME = ('Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36')
SAMSUNG = ('Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 (KHTML, like Gecko) '
           'SamsungBrowser/23.0 Chrome/115.0.0.0 Mobile Safari/537.36')
IPHONE = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 '
          '(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
IPAD = ('Mozilla/5.0 (iPad; CPU OS 16_0 like Mac OS X) AppleWebKit/605.1.15 '
        '(KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1')
ANDROID_TABLET = ('Mozilla/5.0 (Linux; Android 12; SM-X200) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
WIN_EDGE = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0')
LINUX_FF = 'Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0'


class TestUserAgent:
    def test_known_families(self):
        assert ua.parse(ANDROID_CHROME) == {'browser': 'Chrome', 'os': 'Android', 'device_type': 'mobile'}
        assert ua.parse(SAMSUNG)['browser'] == 'Samsung Internet'
        assert ua.parse(IPHONE) == {'browser': 'Safari', 'os': 'iOS', 'device_type': 'mobile'}
        assert ua.parse(IPAD) == {'browser': 'Safari', 'os': 'iPadOS', 'device_type': 'tablet'}
        assert ua.parse(ANDROID_TABLET)['device_type'] == 'tablet'
        assert ua.parse(WIN_EDGE) == {'browser': 'Edge', 'os': 'Windows', 'device_type': 'desktop'}
        assert ua.parse(LINUX_FF) == {'browser': 'Firefox', 'os': 'Linux', 'device_type': 'desktop'}

    def test_unknown_and_empty(self):
        unknown = {'browser': 'Other', 'os': 'Other', 'device_type': 'unknown'}
        assert ua.parse('') == unknown
        assert ua.parse(None) == unknown
        assert ua.parse('python-requests/2.31') == unknown


class TestGeo:
    def test_private_lan_is_school_network(self):
        assert geo.locate('192.168.1.20') == ('', geo.SCHOOL_NETWORK)
        assert geo.locate('127.0.0.1') == ('', geo.SCHOOL_NETWORK)

    def test_cgnat_tailnet_is_school_network(self):
        assert geo.locate('100.101.5.6') == ('', geo.SCHOOL_NETWORK)

    def test_garbage_and_empty(self):
        assert geo.locate('nope') == ('', '')
        assert geo.locate(None) == ('', '')

    def test_public_without_db_is_unknown(self, settings):
        settings.GEOIP_DB_PATH = ''
        geo._reader.cache_clear()
        assert geo.locate('41.77.1.2') == ('', '')

    def test_missing_db_file_fails_soft(self, settings, tmp_path):
        settings.GEOIP_DB_PATH = str(tmp_path / 'missing.mmdb')
        geo._reader.cache_clear()
        try:
            assert geo.locate('41.77.1.2') == ('', '')
        finally:
            geo._reader.cache_clear()

    def test_reader_result_is_country_and_city_only(self, monkeypatch):
        class _Rec:
            class country: iso_code = 'SL'
            class city: name = 'Freetown'
            class location: latitude = 8.48; longitude = -13.23

        class _Reader:
            def city(self, ip):
                return _Rec

        monkeypatch.setattr(geo, '_reader', lambda: _Reader())
        assert geo.locate('41.77.1.2') == ('SL', 'Freetown')

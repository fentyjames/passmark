import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.core import runtime_config
from apps.core.context_processors import social_media as social_media_context_processor


@pytest.fixture(autouse=True)
def _clear_social_cache():
    cache.delete(runtime_config.CACHE_PREFIX + 'social_media')
    yield
    cache.delete(runtime_config.CACHE_PREFIX + 'social_media')


@pytest.fixture
def superadmin(db):
    return get_user_model().objects.create_user(
        email='superadmin@test.com',
        password='Str0ng!pass-x',
        role='superadmin',
        status='active',
    )


@pytest.mark.django_db
def test_social_media_runtime_config_defaults():
    defaults = runtime_config.social_media()
    assert defaults == {
        'facebook': '',
        'x': '',
        'linkedin': '',
        'telegram': '',
        'whatsapp': '',
    }


def test_social_media_runtime_config_validation():
    # Valid URLs
    data = {
        'facebook': 'https://facebook.com/passmark',
        'x': 'https://x.com/passmark',
        'linkedin': 'https://linkedin.com/company/passmark',
        'telegram': 'https://t.me/passmark',
        'whatsapp': 'https://wa.me/1234567890',
    }
    cleaned = runtime_config.validate('social_media', data)
    assert cleaned == data

    # Null / empty allowed to clear
    assert runtime_config.validate('social_media', {'facebook': '', 'x': None}) == {
        'facebook': '',
        'x': None,
    }

    # Invalid URL rejected
    with pytest.raises(ValidationError):
        runtime_config.validate('social_media', {'facebook': 'not a valid url'})

    with pytest.raises(ValidationError):
        runtime_config.validate('social_media', {'facebook': 'ftp://facebook.com'})


@pytest.mark.django_db
def test_social_media_runtime_config_set_and_get(superadmin):
    runtime_config.set_overrides(
        superadmin,
        'social_media',
        {'facebook': 'https://facebook.com/passmark', 'x': 'https://x.com/passmark'},
    )
    current = runtime_config.social_media()
    assert current['facebook'] == 'https://facebook.com/passmark'
    assert current['x'] == 'https://x.com/passmark'
    assert current['linkedin'] == ''


@pytest.mark.django_db
def test_social_media_api_get_and_put(superadmin):
    client = APIClient()
    client.force_authenticate(user=superadmin)

    # In overview / platform-config
    res = client.get('/api/v1/platform-config/')
    assert res.status_code == 200
    assert 'social_media' in res.data['sections']

    # PUT to section
    put_res = client.put(
        '/api/v1/platform-config/sections/social_media/',
        {'facebook': 'https://facebook.com/passmark_official'},
        format='json',
    )
    assert put_res.status_code == 200
    assert put_res.data['facebook']['value'] == 'https://facebook.com/passmark_official'
    assert put_res.data['facebook']['overridden'] is True

    # Reflection in runtime_config
    assert runtime_config.social_media()['facebook'] == 'https://facebook.com/passmark_official'


@pytest.mark.django_db
def test_footer_template_renders_links_and_social(superadmin):
    rf = RequestFactory()
    request = rf.get('/')
    request.user = superadmin

    # Set some social media links
    runtime_config.set_overrides(
        superadmin,
        'social_media',
        {
            'facebook': 'https://facebook.com/passmark',
            'telegram': 'https://t.me/passmark',
        },
    )

    context = {
        'request': request,
        'user': superadmin,
    }
    # Add context processor data
    context.update(social_media_context_processor(request))

    rendered = render_to_string('partials/public_footer.html', context)

    # 1. PassMark Online footer links (About/Partner/Site map pages were retired)
    for href in ('/exams/practice/', '/quizzes/', '/pricing/'):
        assert f'href="{href}"' in rendered

    # 2. Check footer social container and links exist
    assert 'footer-social' in rendered
    assert 'https://facebook.com/passmark' in rendered
    assert 'https://t.me/passmark' in rendered
    assert 'aria-label="Facebook"' in rendered or 'title="Facebook"' in rendered
    assert 'aria-label="X"' in rendered or 'title="X"' in rendered or 'aria-label="Twitter"' in rendered
    assert 'aria-label="LinkedIn"' in rendered or 'title="LinkedIn"' in rendered
    assert 'aria-label="Telegram"' in rendered or 'title="Telegram"' in rendered
    assert 'aria-label="WhatsApp"' in rendered or 'title="WhatsApp"' in rendered

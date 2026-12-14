"""
Tests for local Docker and Nginx deployment configuration.
Verifies that:
1. Retired Next.js frontend is completely removed from docker-compose.local.yml.
2. Nginx configuration proxies the root URL and Service Worker to django_backend.
3. Setup scripts invoke Tailwind CSS build and Django static collection instead of legacy Next.js build.
"""
from pathlib import Path
import re
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_docker_compose_local_no_nextjs():
    compose_path = REPO_ROOT / 'docker-compose.local.yml'
    assert compose_path.exists(), "docker-compose.local.yml must exist"

    content = compose_path.read_text(encoding='utf-8')
    data = yaml.safe_load(content)

    services = data.get('services', {})
    assert 'nextjs' not in services, "nextjs service must not exist in docker-compose.local.yml"

    nginx = services.get('nginx', {})
    nginx_deps = nginx.get('depends_on', [])
    assert 'nextjs' not in nginx_deps, "nginx must not depend on nextjs"
    assert 'django' in nginx_deps, "nginx must depend on django"

    # General sanity check: no stray nextjs references in text
    assert 'nextjs' not in content.lower(), "docker-compose.local.yml must not contain nextjs"
    assert 'frontend/pwa' not in content, "docker-compose.local.yml must not reference frontend/pwa"


def test_nginx_local_conf_proxies_to_django():
    nginx_path = REPO_ROOT / 'nginx' / 'local.conf'
    assert nginx_path.exists(), "nginx/local.conf must exist"

    content = nginx_path.read_text(encoding='utf-8')

    # Must not contain legacy nextjs upstream or routes
    assert 'nextjs_backend' not in content, "nginx/local.conf must not contain nextjs_backend"
    assert 'nextjs:3000' not in content, "nginx/local.conf must not contain nextjs:3000"
    assert '/_next/' not in content, "nginx/local.conf must not contain /_next/ routes"

    # Root location must proxy to django_backend
    assert re.search(r'location\s+/\s+\{\s*proxy_pass\s+http://django_backend;', content), (
        "Root location '/' must proxy to http://django_backend"
    )

    # Service worker location must be explicitly handled with required headers
    assert 'location = /sw.js' in content, "nginx/local.conf must explicitly handle location = /sw.js"
    assert 'proxy_pass http://django_backend/sw.js;' in content
    assert 'add_header Service-Worker-Allowed "/";' in content


def test_setup_local_server_script_cleaned():
    setup_path = REPO_ROOT / 'deploy' / 'setup_local_server.sh'
    assert setup_path.exists(), "deploy/setup_local_server.sh must exist"

    content = setup_path.read_text(encoding='utf-8')

    assert 'frontend/pwa' not in content, "setup_local_server.sh must not reference frontend/pwa"
    assert 'afrilumen_frontend_dist' not in content, "setup_local_server.sh must not reference afrilumen_frontend_dist"
    assert 'npm run build:css' in content, "setup_local_server.sh must build Tailwind CSS"
    assert 'collectstatic' in content, "setup_local_server.sh must collect static files"

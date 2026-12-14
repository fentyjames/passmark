"""URLconf used only by tests/test_upload_scanning.py: plain (non-DRF) Django
views that read request.FILES, plus the real URLs underneath."""
from django.http import HttpResponse
from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt


def plain_upload(request):
    f = request.FILES.get('file')
    return HttpResponse(f'got {f.name if f else "nothing"}')


@csrf_exempt
def plain_upload_exempt(request):
    f = request.FILES.get('file')
    return HttpResponse(f'got {f.name if f else "nothing"}')


urlpatterns = [
    path('scan-test/plain/', plain_upload),
    path('scan-test/api-plain/', csrf_exempt(plain_upload)),
    path('scan-test/exempt/', plain_upload_exempt),
    path('', include('config.urls')),
]

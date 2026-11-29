import hmac
import os

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotFound
from prometheus_client import (
    CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest, multiprocess,
)


REQUESTS = Counter(
    'ihw_api_requests', 'Completed API requests.', ('method', 'route', 'status'),
)
DURATION = Histogram(
    'ihw_api_request_duration_seconds', 'API request duration in seconds.',
    ('method', 'route', 'status'),
)


def record_request(request, status, duration):
    match = getattr(request, 'resolver_match', None)
    route = (match.view_name or match.route) if match else 'unmatched'
    method = request.method if request.method in {'GET', 'POST', 'OPTIONS', 'HEAD', 'PUT', 'PATCH', 'DELETE'} else 'OTHER'
    labels = {'method': method, 'route': route, 'status': str(status)}
    REQUESTS.labels(**labels).inc()
    DURATION.labels(**labels).observe(duration)


def metrics(request):
    if not settings.API_METRICS_ENABLED:
        return HttpResponseNotFound()
    token = settings.API_METRICS_TOKEN
    expected = f'Bearer {token}'
    if (
        not token
        or request.META.get('REMOTE_ADDR') not in ('127.0.0.1', '::1')
        or any(
            name in request.META for name in (
                'HTTP_FORWARDED', 'HTTP_X_REAL_IP', 'HTTP_X_FORWARDED_FOR',
                'HTTP_X_FORWARDED_HOST', 'HTTP_X_FORWARDED_PROTO',
            )
        )
        or not hmac.compare_digest(
            request.headers.get('Authorization', '').encode('utf-8'), expected.encode('utf-8'),
        )
    ):
        return HttpResponseForbidden()
    if os.environ.get('PROMETHEUS_MULTIPROC_DIR'):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        payload = generate_latest(registry)
    else:
        payload = generate_latest()
    return HttpResponse(payload, content_type=CONTENT_TYPE_LATEST)

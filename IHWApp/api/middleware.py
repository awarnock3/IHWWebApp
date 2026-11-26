import hashlib
import logging
import time

from django.conf import settings


logger = logging.getLogger('api.performance')
API_PREFIX = '/api/v1/'


def _matches_etag(if_none_match, etag):
    if not if_none_match:
        return False
    requested = {tag.strip() for tag in if_none_match.split(',')}
    normalized = {tag[2:] if tag.startswith('W/') else tag for tag in requested}
    return '*' in requested or etag in normalized


def _log_slow_request(request, status_code, duration, threshold):
    if duration >= threshold:
        logger.warning(
            '%s %s status=%s duration_ms=%.1f',
            request.method,
            request.path_info,
            status_code,
            duration * 1000,
        )


class APIResponseMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        response = self.get_response(request)
        duration = time.perf_counter() - started

        if request.path_info.startswith(API_PREFIX):
            for name, value in getattr(request, 'api_rate_limit_headers', {}).items():
                response[name] = value

            cache_control = response.get('Cache-Control', '').lower()
            if (
                request.method == 'GET'
                and response.status_code == 200
                and not response.streaming
                and 'max-age=' in cache_control
            ):
                etag = f'"{hashlib.sha256(response.content).hexdigest()}"'
                response['ETag'] = etag
                if _matches_etag(request.headers.get('If-None-Match'), etag):
                    response.status_code = 304
                    response.content = b''
                    response.headers.pop('Content-Type', None)
                    response.headers.pop('Content-Length', None)

            threshold = settings.API_SLOW_REQUEST_SECONDS
            if response.streaming:
                streaming_content = response.streaming_content

                def measured_stream():
                    try:
                        yield from streaming_content
                    finally:
                        _log_slow_request(
                            request,
                            response.status_code,
                            time.perf_counter() - started,
                            threshold,
                        )

                response.streaming_content = measured_stream()
            else:
                _log_slow_request(request, response.status_code, duration, threshold)

        return response

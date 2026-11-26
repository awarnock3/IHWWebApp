from django.http import StreamingHttpResponse
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, override_settings

from .middleware import APIResponseMiddleware
from .contract_testing import assert_matches_contract


class APIHardeningTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_api_responses_include_rate_limit_headers(self):
        response = self.client.get(
            '/api/v1/identity/',
            HTTP_HOST='localhost',
            HTTP_X_FORWARDED_FOR='198.51.100.10',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['X-RateLimit-Limit'], '100')
        self.assertTrue(response['X-RateLimit-Remaining'].isdigit())
        self.assertTrue(response['X-RateLimit-Reset'].isdigit())

    def test_anonymous_rate_limit_returns_a_contract_error_after_100_requests(self):
        for _ in range(100):
            response = self.client.get(
                '/api/v1/identity/',
                HTTP_HOST='localhost',
                HTTP_X_FORWARDED_FOR='198.51.100.11',
            )
            self.assertEqual(response.status_code, 200)

        response = assert_matches_contract(
            self,
            '/api/v1/identity/',
            '/identity/',
            429,
            headers={'HTTP_X_FORWARDED_FOR': '198.51.100.11'},
        )

        self.assertEqual(response.json()['error']['code'], 'rate_limited')
        self.assertEqual(response['X-RateLimit-Limit'], '100')
        self.assertEqual(response['X-RateLimit-Remaining'], '0')
        self.assertTrue(response['X-RateLimit-Reset'].isdigit())
        self.assertTrue(response['Retry-After'].isdigit())

    def test_openapi_response_supports_etag_revalidation(self):
        first = self.client.get('/api/v1/openapi.json', HTTP_HOST='localhost')

        self.assertEqual(first.status_code, 200)
        etag = first['ETag']
        self.assertTrue(etag.startswith('"'))
        self.assertEqual(first['Cache-Control'], 'public, max-age=3600')

        second = self.client.get(
            '/api/v1/openapi.json',
            HTTP_HOST='localhost',
            HTTP_IF_NONE_MATCH=etag,
        )

        self.assertEqual(second.status_code, 304)
        self.assertEqual(second.content, b'')

    @override_settings(API_SLOW_REQUEST_SECONDS=0)
    def test_slow_api_requests_are_logged_with_status_and_path(self):
        with self.assertLogs('api.performance', level='WARNING') as captured:
            response = self.client.get('/api/v1/identity/', HTTP_HOST='localhost')

        self.assertEqual(response.status_code, 200)
        self.assertIn('GET /api/v1/identity/', captured.output[0])
        self.assertIn('status=200', captured.output[0])

    @override_settings(API_SLOW_REQUEST_SECONDS=0)
    def test_streamed_api_responses_are_logged_after_streaming(self):
        request = RequestFactory().get('/api/v1/stream/')
        middleware = APIResponseMiddleware(
            lambda _: StreamingHttpResponse(iter((b'data',))),
        )
        response = middleware(request)

        with self.assertLogs('api.performance', level='WARNING') as captured:
            self.assertEqual(b''.join(response.streaming_content), b'data')

        self.assertIn('GET /api/v1/stream/', captured.output[0])

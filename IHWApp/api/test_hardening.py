import os
from pathlib import Path
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from django.http import HttpResponse, StreamingHttpResponse
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import resolve
from prometheus_client import REGISTRY

from .middleware import APIResponseMiddleware
from .contract_testing import assert_matches_contract


class RegressionScriptTests(SimpleTestCase):
    def test_script_accepts_missing_examples_but_fails_on_server_errors(self):
        class Handler(BaseHTTPRequestHandler):
            fail_identity = False

            def do_GET(self):
                if self.fail_identity and self.path.endswith('/identity/'):
                    status = 500
                elif '/observations/349243/' in self.path or '/observatories/1714/' in self.path:
                    status = 404
                else:
                    status = 200
                self.send_response(status)
                self.end_headers()

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.end_headers()

            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = os.environ.copy()
        env['API_BASE_URL'] = f'http://127.0.0.1:{server.server_port}/api/v1'
        env['OBSERVATION_ID'] = '349243'
        env['OBSERVATORY_ID'] = '1714'
        script = Path(__file__).resolve().parents[2] / 'api_regression.sh'

        passed = subprocess.run(
            ['bash', str(script)], env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        self.assertIn('404', passed.stdout)

        Handler.fail_identity = True
        failed = subprocess.run(
            ['bash', str(script)], env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('500', failed.stdout + failed.stderr)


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

    @override_settings(API_METRICS_ENABLED=True)
    def test_metrics_count_api_requests_without_query_parameters(self):
        labels = {'method': 'GET', 'route': 'api:identity', 'status': '200'}
        before = REGISTRY.get_sample_value('ihw_api_requests_total', labels) or 0
        response = self.client.get('/api/v1/identity/?observer=private', HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(REGISTRY.get_sample_value('ihw_api_requests_total', labels), before + 1)
        count = REGISTRY.get_sample_value('ihw_api_request_duration_seconds_count', labels)
        self.assertIsNotNone(count)
        self.assertGreaterEqual(count, 1)

    @override_settings(API_METRICS_ENABLED=True)
    def test_metrics_use_route_names_instead_of_resource_identifiers(self):
        labels = {'method': 'GET', 'route': 'api:observation-detail', 'status': '404'}
        before = REGISTRY.get_sample_value('ihw_api_requests_total', labels) or 0
        request = RequestFactory().get('/api/v1/observations/987654321/?q=private')
        request.resolver_match = resolve('/api/v1/observations/987654321/')
        APIResponseMiddleware(lambda _: HttpResponse(status=404))(request)
        self.assertEqual(REGISTRY.get_sample_value('ihw_api_requests_total', labels), before + 1)

    @override_settings(API_METRICS_ENABLED=True)
    def test_streaming_metrics_are_recorded_after_consumption(self):
        labels = {'method': 'GET', 'route': 'api:identity', 'status': '200'}
        before = REGISTRY.get_sample_value('ihw_api_requests_total', labels) or 0
        request = RequestFactory().get('/api/v1/identity/')
        request.resolver_match = resolve('/api/v1/identity/')
        response = APIResponseMiddleware(lambda _: StreamingHttpResponse(iter((b'data',))))(request)
        self.assertEqual(REGISTRY.get_sample_value('ihw_api_requests_total', labels) or 0, before)
        self.assertEqual(b''.join(response.streaming_content), b'data')
        self.assertEqual(REGISTRY.get_sample_value('ihw_api_requests_total', labels), before + 1)

    @override_settings(API_METRICS_ENABLED=True)
    def test_closed_unconsumed_stream_is_counted_once(self):
        labels = {'method': 'GET', 'route': 'api:identity', 'status': '200'}
        before = REGISTRY.get_sample_value('ihw_api_requests_total', labels) or 0
        request = RequestFactory().get('/api/v1/identity/')
        request.resolver_match = resolve('/api/v1/identity/')
        response = APIResponseMiddleware(lambda _: StreamingHttpResponse(iter((b'data',))))(request)
        response.close()
        self.assertEqual(REGISTRY.get_sample_value('ihw_api_requests_total', labels), before + 1)

    @override_settings(API_METRICS_ENABLED=True, API_METRICS_TOKEN='test-token')
    def test_metrics_endpoint_requires_loopback_and_token(self):
        path = '/_monitoring/metrics'
        self.assertEqual(self.client.get(path, HTTP_HOST='localhost').status_code, 403)
        self.assertEqual(self.client.get(
            path, HTTP_HOST='localhost', REMOTE_ADDR='192.0.2.1',
            HTTP_AUTHORIZATION='Bearer test-token',
        ).status_code, 403)
        self.assertEqual(self.client.get(
            path, HTTP_HOST='localhost', HTTP_X_FORWARDED_FOR='192.0.2.1',
            HTTP_AUTHORIZATION='Bearer test-token',
        ).status_code, 403)
        response = self.client.get(path, HTTP_HOST='localhost', HTTP_AUTHORIZATION='Bearer test-token')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'ihw_api_requests')

    @override_settings(API_METRICS_ENABLED=False)
    def test_metrics_endpoint_is_disabled_by_default(self):
        self.assertEqual(self.client.get('/_monitoring/metrics', HTTP_HOST='localhost').status_code, 404)

    @override_settings(API_METRICS_ENABLED=True, API_METRICS_TOKEN='test-token')
    def test_metrics_endpoint_rejects_forwarded_headers(self):
        for header in ('HTTP_FORWARDED', 'HTTP_X_REAL_IP', 'HTTP_X_FORWARDED_HOST'):
            with self.subTest(header=header):
                response = self.client.get(
                    '/_monitoring/metrics', HTTP_HOST='localhost',
                    HTTP_AUTHORIZATION='Bearer test-token', **{header: '192.0.2.1'},
                )
                self.assertEqual(response.status_code, 403)

    @override_settings(API_METRICS_ENABLED=True, API_METRICS_TOKEN='test-token')
    def test_metrics_endpoint_rejects_non_ascii_credentials(self):
        response = self.client.get(
            '/_monitoring/metrics', HTTP_HOST='localhost',
            HTTP_AUTHORIZATION='Bearer \u00e9',
        )
        self.assertEqual(response.status_code, 403)

    def test_metrics_scrape_aggregates_multiple_processes(self):
        worker = """
import django
django.setup()
from django.test import Client
assert Client().get('/api/v1/identity/', HTTP_HOST='localhost').status_code == 200
"""
        scrape = """
import django
django.setup()
from django.test import Client
response = Client().get('/_monitoring/metrics', HTTP_HOST='localhost',
                        HTTP_AUTHORIZATION='Bearer test-token')
assert response.status_code == 200
print(response.content.decode())
"""
        with tempfile.TemporaryDirectory() as directory:
            metrics_dir = Path(directory) / 'metrics'
            metrics_dir.mkdir()
            env_file = Path(directory) / 'ihwapp.env'
            env_file.write_text(
                f'PROMETHEUS_MULTIPROC_DIR={metrics_dir}\n'
                'API_METRICS_ENABLED=true\nAPI_METRICS_TOKEN=test-token\n',
                encoding='utf-8',
            )
            env = dict(os.environ, DJANGO_ENV_FILE=str(env_file))
            for name in ('PROMETHEUS_MULTIPROC_DIR', 'API_METRICS_ENABLED', 'API_METRICS_TOKEN'):
                env.pop(name, None)
            for _ in range(2):
                subprocess.run([sys.executable, '-c', worker], env=env, check=True, capture_output=True)
            result = subprocess.run(
                [sys.executable, '-c', scrape], env=env, check=True,
                capture_output=True, text=True,
            )
        self.assertIn(
            'ihw_api_requests_total{method="GET",route="api:identity",status="200"} 2.0',
            result.stdout,
        )

    @override_settings(API_METRICS_ENABLED=True)
    def test_async_stream_records_metrics_after_consumption(self):
        labels = {'method': 'GET', 'route': 'api:identity', 'status': '200'}
        before = REGISTRY.get_sample_value('ihw_api_requests_total', labels) or 0
        request = RequestFactory().get('/api/v1/identity/')
        request.resolver_match = resolve('/api/v1/identity/')

        async def chunks():
            yield b'data'

        response = APIResponseMiddleware(lambda _: StreamingHttpResponse(chunks()))(request)

        async def consume():
            return b''.join([chunk async for chunk in response.streaming_content])

        self.assertEqual(asyncio.run(consume()), b'data')
        self.assertEqual(REGISTRY.get_sample_value('ihw_api_requests_total', labels), before + 1)

    @override_settings(API_METRICS_ENABLED=True)
    def test_unknown_method_and_unmatched_route_are_bounded(self):
        labels = {'method': 'OTHER', 'route': 'unmatched', 'status': '500'}
        before = REGISTRY.get_sample_value('ihw_api_requests_total', labels) or 0
        request = RequestFactory().generic('PRIVATE-METHOD', '/api/v1/private-value/')
        APIResponseMiddleware(lambda _: HttpResponse(status=500))(request)
        self.assertEqual(REGISTRY.get_sample_value('ihw_api_requests_total', labels), before + 1)
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import asyncio

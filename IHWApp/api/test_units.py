"""Unit tests for small API helpers: error handler, renderers, throttle, metrics."""
import os
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase, override_settings
from rest_framework.request import Request

from api.exceptions import api_exception_handler
from api.metrics import metrics
from api.throttling import ApiAnonymousRateThrottle
from api.views import BinaryRenderer, CSVRenderer


class ExceptionHandlerTests(SimpleTestCase):
    def test_non_api_exceptions_are_left_to_django(self):
        self.assertIsNone(api_exception_handler(ValueError('boom'), {}))


class RendererTests(SimpleTestCase):
    def test_csv_renderer_encodes_text_and_passes_bytes_through(self):
        renderer = CSVRenderer()
        self.assertEqual(renderer.render('a,b\n'), b'a,b\n')
        self.assertEqual(renderer.render(b'a,b\n'), b'a,b\n')

    def test_csv_renderer_refuses_structured_data(self):
        with self.assertRaises(TypeError):
            CSVRenderer().render({'results': []})

    def test_binary_renderer_never_renders_inline(self):
        with self.assertRaises(TypeError):
            BinaryRenderer().render(b'data')


class ThrottleTests(SimpleTestCase):
    def test_throttle_without_a_rate_allows_the_request(self):
        throttle = ApiAnonymousRateThrottle()
        throttle.rate = None
        request = Request(RequestFactory().get('/api/v1/identity/'))
        self.assertTrue(throttle.allow_request(request, None))
        self.assertFalse(hasattr(request._request, 'api_rate_limit_headers'))


@override_settings(API_METRICS_ENABLED=True, API_METRICS_TOKEN='secret')
class MultiprocessMetricsTests(SimpleTestCase):
    def test_multiprocess_directory_is_aggregated(self):
        request = RequestFactory().get(
            '/_monitoring/metrics', REMOTE_ADDR='127.0.0.1', HTTP_AUTHORIZATION='Bearer secret',
        )
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'PROMETHEUS_MULTIPROC_DIR': directory}):
            response = metrics(request)
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/plain', response['Content-Type'])

import json

import yaml
from django.contrib.staticfiles.finders import find
from django.test import SimpleTestCase


class OpenAPIDocumentationTests(SimpleTestCase):
    def test_vendored_documentation_assets_are_discoverable(self):
        for asset in (
            'api/vendor/swagger-ui/swagger-ui-bundle.js',
            'api/vendor/swagger-ui/swagger-ui.css',
            'api/vendor/redoc/redoc.standalone.js',
        ):
            with self.subTest(asset=asset):
                self.assertIsNotNone(find(asset))

    def test_yaml_and_json_endpoints_serve_the_same_bundle(self):
        yaml_response = self.client.get(
            '/api/v1/openapi.yaml',
            HTTP_HOST='localhost',
        )
        json_response = self.client.get(
            '/api/v1/openapi.json',
            HTTP_HOST='localhost',
        )

        self.assertEqual(yaml_response['Content-Type'], 'application/yaml')
        self.assertEqual(json_response['Content-Type'], 'application/json')
        self.assertEqual(
            yaml.safe_load(yaml_response.content),
            json.loads(json_response.content),
        )
        self.assertIn('/observations/', json.loads(json_response.content)['paths'])

    def test_swagger_ui_uses_local_assets_and_the_api_spec(self):
        response = self.client.get('/api/v1/docs/', HTTP_HOST='localhost')

        self.assertContains(response, '/api/v1/openapi.json')
        self.assertContains(
            response,
            '/static/api/vendor/swagger-ui/swagger-ui-bundle.js',
        )
        self.assertContains(
            response,
            '/static/api/vendor/swagger-ui/swagger-ui.css',
        )
        self.assertNotContains(response, 'https://')

    def test_redoc_uses_local_assets_and_the_api_spec(self):
        response = self.client.get('/api/v1/redoc/', HTTP_HOST='localhost')

        self.assertContains(response, '/api/v1/openapi.json')
        self.assertContains(
            response,
            '/static/api/vendor/redoc/redoc.standalone.js',
        )
        self.assertContains(response, 'disable-telemetry="true"')
        self.assertNotContains(response, 'https://')

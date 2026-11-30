import json

import jsonschema_rs
import yaml
from django.contrib.staticfiles.finders import find
from django.test import SimpleTestCase


class OpenAPIDocumentationTests(SimpleTestCase):
    def test_evaluate_contract_accepts_each_list_rule_and_its_parameters(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        self.assertIn('/evaluate/', spec['paths'])
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        requests = (
            {'rule': 'GetObservations', 'parameters': {'network': 'ASTR,LSPN', 'limit': '10'}},
            {'rule': 'GetNetworks', 'parameters': {'limit': '10'}},
            {'rule': 'GetSubnets', 'parameters': {'network': 'ASTR'}},
            {'rule': 'GetObservatories', 'parameters': {'name': 'Hoban'}},
            {'rule': 'GetObservers', 'parameters': {'name': 'Hoban', 'limit': '10'}},
            {'rule': 'GetEphemeris', 'parameters': {'start_date': '1985-01-01'}},
            {'rule': 'GetFiles', 'parameters': {'filename': 'halley', 'file_type': 'DATA'}},
        )
        for request in requests:
            with self.subTest(request=request):
                self.assertTrue(validator.is_valid(request))
        for request in (
            {'rule': 'GetUnknown', 'parameters': {}},
            {'rule': 'GetObservers', 'parameters': {'unknown': 'Hoban'}},
            {'rule': 'GetObservers', 'parameters': {'limit': 10}},
        ):
            with self.subTest(request=request):
                self.assertFalse(validator.is_valid(request))

    def test_evaluate_success_contract_requires_string_count_and_items(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        self.assertIn('/evaluate/', spec['paths'])
        schema = spec['paths']['/evaluate/']['post']['responses']['200']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        response = {
            'rule': 'GetObservers', 'status': 'success', 'count': '1',
            'params': {'search': 'Hoban', 'limit': '10'},
            'items': [{'name': "A'HEARN,M/HOBAN,S"}],
        }
        self.assertTrue(validator.is_valid(response))
        self.assertFalse(validator.is_valid({**response, 'count': 1}))
        self.assertFalse(validator.is_valid({**response, 'items': [{'name': 123}]}))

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

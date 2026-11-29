import json

from django.test import SimpleTestCase

from .contract_testing import SPEC_PATH, assert_matches_contract


class DiscoveryEndpointTests(SimpleTestCase):
    def test_identity_matches_contract_and_names_the_api(self):
        response = assert_matches_contract(self, '/api/v1/identity/', '/identity/', 200)

        body = response.json()
        self.assertEqual(body['api_version'], 'v1')
        self.assertTrue(body['read_only'])
        self.assertEqual(body['documentation']['openapi_json'], '/api/v1/openapi.json')

    def test_help_matches_contract_and_lists_every_contract_operation(self):
        response = assert_matches_contract(self, '/api/v1/help/', '/help/', 200)

        spec = json.loads(SPEC_PATH.read_text())
        expected = {
            (method.upper(), path)
            for path, item in spec['paths'].items()
            for method in ('get', 'post')
            if method in item
        }
        listed = {(op['method'], op['path']) for op in response.json()['operations']}
        self.assertEqual(listed, expected)

    def test_discovery_routes_accept_optional_trailing_slashes(self):
        for name in ('identity', 'help'):
            for suffix in ('', '/'):
                with self.subTest(route=name + suffix):
                    response = self.client.get(f'/api/v1/{name}{suffix}')
                    self.assertEqual(response.status_code, 200)

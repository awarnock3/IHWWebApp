import json

import jsonschema_rs
import yaml
from django.contrib.staticfiles.finders import find
from django.test import SimpleTestCase


class OpenAPIDocumentationTests(SimpleTestCase):
    def test_radio_filters_are_in_get_and_evaluate_contracts(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        params = {
            p['name'] for p in spec['paths']['/observations/']['get']['parameters']
            if 'name' in p
        }
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        for prefix in ('rscn', 'rsoc', 'rsoh', 'rsrdr', 'rssl', 'rsuv'):
            expected = {
                f'{prefix}_min_frequency', f'{prefix}_max_frequency',
                f'{prefix}_min_bandwidth', f'{prefix}_max_bandwidth', f'{prefix}_data_type',
            }
            with self.subTest(subnet=prefix):
                self.assertTrue(expected <= params)
                parameters = {
                    name: 'line' if name.endswith('_data_type') else '10'
                    for name in expected
                }
                self.assertTrue(validator.is_valid({'rule': 'GetObservations', 'parameters': parameters}))
                self.assertFalse(validator.is_valid({
                    'rule': 'GetObservations', 'parameters': {f'{prefix}_min_frequency': 'invalid'},
                }))

    def test_meteor_filters_are_in_get_and_evaluate_contracts(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        params = {
            p['name'] for p in spec['paths']['/observations/']['get']['parameters']
            if 'name' in p
        }
        expected = {'msnrdr_shower', 'msnrdr_min_total_count', 'msnrdr_max_total_count', 'msnvis_shower'}
        self.assertTrue(expected <= params)
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        self.assertTrue(validator.is_valid({
            'rule': 'GetObservations',
            'parameters': {'msnrdr_shower': 'ORIONID', 'msnrdr_min_total_count': '20'},
        }))
        self.assertTrue(validator.is_valid({
            'rule': 'GetObservations', 'parameters': {'msnvis_shower': 'ORIONID'},
        }))
        self.assertFalse(validator.is_valid({
            'rule': 'GetObservations', 'parameters': {'msnrdr_min_total_count': '1.5'},
        }))

    def test_imaging_filters_are_in_get_and_evaluate_contracts(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        params = {
            p['name'] for p in spec['paths']['/observations/']['get']['parameters']
            if 'name' in p
        }
        expected = {
            'lspn_filter', 'lspn_detector', 'lspn_min_exposure',
            'lspn_max_exposure', 'lspn_data_quality', 'nnsn_filter',
            'nnsn_min_exposure', 'nnsn_max_exposure', 'nnsn_data_quality',
        }
        self.assertTrue(expected <= params)
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        parameters = {name: '120' if 'exposure' in name else 'V' for name in expected}
        self.assertTrue(validator.is_valid({'rule': 'GetObservations', 'parameters': parameters}))

    def test_photometry_filters_are_in_get_and_evaluate_contracts(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        params = {
            p['name'] for p in spec['paths']['/observations/']['get']['parameters']
            if 'name' in p
        }
        expected = {
            'pflx_filter', 'pflx_min_log_flux', 'pflx_max_log_flux',
            'pmag_filter', 'pmag_min_magnitude', 'pmag_max_magnitude',
            'ppol_filter', 'ppol_min_polarization', 'ppol_max_polarization',
            'psto_filter',
        }
        self.assertTrue(expected <= params)
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        parameters = {name: '-1' if '_min_' in name or '_max_' in name else 'V' for name in expected}
        self.assertTrue(validator.is_valid({'rule': 'GetObservations', 'parameters': parameters}))

    def test_spectral_and_infrared_filters_are_in_get_and_evaluate_contracts(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        params = {
            p['name'] for p in spec['paths']['/observations/']['get']['parameters']
            if 'name' in p
        }
        expected = {
            'irim_filter', 'irph_type',
            'irsp_min_wavelength', 'irsp_max_wavelength',
            'irsp_min_resolution', 'irsp_max_resolution',
            'spectra_min_wavelength', 'spectra_max_wavelength',
            'spectra_min_resolution', 'spectra_max_resolution', 'spectra_quality',
        }
        self.assertTrue(expected <= params)
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        for parameters in (
            {'irsp_min_wavelength': '3.2', 'irsp_max_resolution': '0.1'},
            {'spectra_min_wavelength': '4000', 'spectra_quality': 'good'},
            {'irim_filter': 'K', 'irph_type': 'flux'},
        ):
            with self.subTest(parameters=parameters):
                self.assertTrue(validator.is_valid({'rule': 'GetObservations', 'parameters': parameters}))

    def test_amateur_filters_are_in_get_and_evaluate_contracts(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        params = {
            p['name'] for p in spec['paths']['/observations/']['get']['parameters']
            if 'name' in p
        }
        expected = {
            'amvis_min_magnitude', 'amvis_max_magnitude',
            'amvis_min_tail_length', 'amvis_max_tail_length',
            'amdr_instrument', 'ampg_emulsion', 'amsp_instrument',
        }
        self.assertTrue(expected <= params)
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        self.assertTrue(validator.is_valid({
            'rule': 'GetObservations',
            'parameters': {'amvis_min_magnitude': '6', 'amvis_max_tail_length': '10'},
        }))

    def test_field_projection_contract_is_specific_to_each_resource(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        examples = (
            ('/observations/', 'observer', 'note'),
            ('/observations/{id}/', 'note', 'availability'),
            ('/files/', 'availability', 'observer'),
            ('/networks/', 'subnet_count', 'availability'),
            ('/subnets/', 'has_metadata_table', 'observer'),
            ('/observatories/', 'location', 'observation_count'),
            ('/observers/', 'observation_count', 'location'),
            ('/ephemeris/', 'decl', 'observer'),
        )
        for path, valid, invalid in examples:
            with self.subTest(path=path):
                operation = spec['paths'][path]
                params = operation.get('parameters', []) + operation['get'].get('parameters', [])
                fields = next(
                    (spec['components']['parameters'][p['$ref'].split('/')[-1]]
                     if '$ref' in p else p)
                    for p in params
                    if (p.get('name') == 'fields' or p.get('$ref', '').split('/')[-1].startswith('fields'))
                )
                validator = jsonschema_rs.validator_for({**fields['schema'], 'components': spec['components']})
                self.assertTrue(validator.is_valid(f' {valid}, {valid} '))
                self.assertTrue(validator.is_valid(f'\x1c{valid}\x1c'))
                self.assertFalse(validator.is_valid(invalid))
                self.assertFalse(validator.is_valid(f'{valid},'))

    def test_file_network_contract_enforces_comma_separated_code_lengths(self):
        from api.views import FileParameters

        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        param = next(p for p in spec['paths']['/files/']['get']['parameters'] if p.get('name') == 'network')
        validator = jsonschema_rs.validator_for({**param['schema'], 'components': spec['components']})
        self.assertTrue(validator.is_valid(' AMAT, LSPN '))
        self.assertTrue(validator.is_valid('\x1c' * 9 + 'AMAT'))
        self.assertTrue(validator.is_valid(''))
        self.assertFalse(validator.is_valid('TOO-LONG-CODE'))
        self.assertFalse(validator.is_valid('AMAT,,LSPN'))
        self.assertFalse(validator.is_valid('AM\x00AT'))
        padded = ' ' * 81 + 'AMAT'
        self.assertTrue(FileParameters(data={'network': padded}).is_valid())
        self.assertTrue(validator.is_valid(padded))

        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        self.assertTrue(validator.is_valid({'rule': 'GetFiles', 'parameters': {'network': padded}}))

    def test_astrometry_image_quality_contract_permits_ignored_empty_query(self):
        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        param = next(
            p for p in spec['paths']['/observations/']['get']['parameters']
            if p.get('name') == 'astrom_image_quality'
        )
        self.assertTrue(jsonschema_rs.validator_for(param['schema']).is_valid(''))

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
            {'rule': 'GetObservers', 'parameters': {'fields': 'location'}},
            {'rule': 'GetFiles', 'parameters': {'fields': 'observer'}},
            {'rule': 'GetObservations', 'parameters': {'max_decl': 'not-a-number'}},
            {'rule': 'GetObservations', 'parameters': {'astrom_min_magnitude': 'bad'}},
            {'rule': 'GetNetworks', 'parameters': {'limit': '999'}},
            {'rule': 'GetFiles', 'parameters': {'offset': '-1'}},
        ):
            with self.subTest(request=request):
                self.assertFalse(validator.is_valid(request))

    def test_evaluate_contract_accepts_unicode_numeric_strings(self):
        from api.serializers import ObservationFilterSerializer
        from api.views import CatalogParameters

        spec = json.loads(self.client.get('/api/v1/openapi.json').content)
        schema = spec['paths']['/evaluate/']['post']['requestBody']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        for rule, parameters, serializer in (
            ('GetNetworks', {'limit': '١', 'offset': '١_٠'}, CatalogParameters),
            ('GetObservations', {'max_decl': '١.٥'}, ObservationFilterSerializer),
        ):
            with self.subTest(parameters=parameters):
                self.assertTrue(serializer(data=parameters).is_valid())
                self.assertTrue(validator.is_valid({'rule': rule, 'parameters': parameters}))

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

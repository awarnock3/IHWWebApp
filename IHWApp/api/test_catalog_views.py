import json
from datetime import datetime, timezone
import jsonschema_rs
from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase

from core.models import ApxIhwObscodes, IdxMetaCommon, IhwFiles, IhwNetwork, IhwSubnet
from .contract_testing import SPEC_PATH, assert_matches_contract


class CatalogAPITests(TransactionTestCase):
    models = (IhwNetwork, IhwSubnet, IhwFiles, IdxMetaCommon, ApxIhwObscodes)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.schema_editor() as editor:
            for model in cls.models:
                editor.create_model(model)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            for model in reversed(cls.models):
                editor.delete_model(model)
        super().tearDownClass()

    def setUp(self):
        for model in reversed(self.models):
            model.objects.all().delete()
        self.amateur = IhwNetwork.objects.create(netnum=1, discipline='AMAT', name='Amateur')
        self.large = IhwNetwork.objects.create(netnum=2, discipline='LSPN', name='Large Scale')
        IhwNetwork.objects.create(netnum=3, discipline='EMPTY', name='Empty')
        self.visual = IhwSubnet.objects.create(
            subnet='AMV', subnet_name='Visual', discipline=self.amateur,
        )
        self.other = IhwSubnet.objects.create(
            subnet='LSPN', subnet_name='Large Scale', discipline=self.large,
        )
        self.empty = IhwSubnet.objects.create(
            subnet='UNMAPPED', subnet_name=None, discipline=self.amateur,
        )
        for i, (network, subnet, observer, day) in enumerate((
            (self.amateur, self.visual, 'Alice', 1),
            (self.amateur, self.visual, 'Alice', 2),
            (self.large, self.other, 'Alice', 3),
            (self.large, self.other, 'Bob', 4),
        ), start=1):
            file = IhwFiles.objects.create(
                filename=f'{i}.fit', subnet=subnet, type='FITS',
                arch_ver='1', digest=str(i) * 32, filesize=10,
            )
            IdxMetaCommon.objects.create(
                network=network, idxfileid=file, date_obs=datetime(1986, 1, day, tzinfo=timezone.utc),
                net_num=i, observer=observer, syscode='SYS', note_flag=0,
                object='Halley', linenum=i,
            )
        IdxMetaCommon.objects.create(
            network=self.amateur, idxfileid=None,
            date_obs=datetime(1986, 1, 5, tzinfo=timezone.utc),
            net_num=5, observer='Alice', syscode='SYS', note_flag=0,
            object='Halley', linenum=5,
        )
        self.observatory = ApxIhwObscodes.objects.create(
            system='ABC', observatory='Observatory One', location='Hawaii',
            instrument='Camera', lon=-155.1, lat=19.2, subdiscipline=self.visual.pk,
            telescope='Scope', aperture=1.5,
        )
        ApxIhwObscodes.objects.create(system='DEF', observatory='Other')

    def test_network_counts_do_not_multiply_observations_by_subnets(self):
        response = assert_matches_contract(self, '/api/v1/networks/', '/networks/', 200)
        results = {item['code']: item for item in response.json()['results']}
        self.assertEqual(results['AMAT']['subnet_count'], 2)
        self.assertEqual(results['AMAT']['observation_count'], 2)
        self.assertEqual(results['LSPN']['observation_count'], 2)
        self.assertEqual(results['EMPTY']['subnet_count'], 0)
        self.assertEqual(results['EMPTY']['observation_count'], 0)

    def test_subnets_filter_by_network_code_and_report_metadata(self):
        response = assert_matches_contract(
            self, '/api/v1/subnets/?network=amat', '/subnets/', 200,
        )
        results = {item['code']: item for item in response.json()['results']}
        self.assertEqual(set(results), {'AMV', 'UNMAPPED'})
        self.assertEqual(results['AMV']['network']['code'], 'AMAT')
        self.assertEqual(results['AMV']['observation_count'], 2)
        self.assertEqual(results['AMV']['metadata_table'], 'idx_meta_amvis')
        self.assertTrue(results['AMV']['has_metadata_table'])
        self.assertIsNone(results['UNMAPPED']['metadata_table'])
        self.assertFalse(results['UNMAPPED']['has_metadata_table'])
        self.assertEqual(results['UNMAPPED']['observation_count'], 0)
        assert_matches_contract(self, '/api/v1/subnets/?network=AMAT,,LSPN', '/subnets/', 400)
        self.assertEqual(self.client.get('/api/v1/subnets/?network=UNKNOWN').json()['count'], 0)
        self.assertEqual(self.client.get('/api/v1/subnets/?network=AMAT,LSPN').json()['count'], 3)

    def test_observatory_search_and_detail(self):
        for term in ('abc', 'one', 'hawaii', 'camera'):
            response = self.client.get('/api/v1/observatories/', {'search': term})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([item['id'] for item in response.json()['results']], [self.observatory.pk])
        response = assert_matches_contract(
            self, f'/api/v1/observatories/{self.observatory.pk}/',
            '/observatories/{id}/', 200,
        )
        self.assertEqual(response.json()['longitude'], -155.1)
        self.assertEqual(response.json()['latitude'], 19.2)
        self.assertEqual(self.client.get(f'/api/v1/observatories/{self.observatory.pk}').status_code, 200)
        assert_matches_contract(self, '/api/v1/observatories/99999/', '/observatories/{id}/', 404)
        assert_matches_contract(self, '/api/v1/observatories/', '/observatories/', 200)

    def test_observers_aggregate_file_backed_records_and_networks(self):
        response = assert_matches_contract(
            self, '/api/v1/observers/?search=ali', '/observers/', 200,
        )
        alice = response.json()['results'][0]
        self.assertEqual(response.json()['count'], 1)
        self.assertEqual(alice['name'], 'Alice')
        self.assertEqual(alice['observation_count'], 3)
        self.assertEqual({network['code'] for network in alice['networks']}, {'AMAT', 'LSPN'})
        self.assertEqual(alice['date_range'], {'first': '1986-01-01', 'last': '1986-01-03'})
        self.assertEqual(self.client.get('/api/v1/observers/', {'search': 'x' * 65}).status_code, 400)

    def test_name_filters_match_substrings_and_combine_with_search(self):
        self.client.defaults['REMOTE_ADDR'] = '192.0.2.15'
        IdxMetaCommon.objects.filter(observer='Alice').update(observer="A'HEARN,M/HOBAN,S")
        cases = (
            ('observers', 'GetObservers', {'name': 'hObAn'}, ["A'HEARN,M/HOBAN,S"]),
            ('observers', 'GetObservers', {'name': 'hoban', 'search': 'hearn'}, ["A'HEARN,M/HOBAN,S"]),
            ('observers', 'GetObservers', {'name': 'hoban', 'search': 'bob'}, []),
            ('observatories', 'GetObservatories', {'name': 'vAtOrY'}, ['Observatory One']),
            ('observatories', 'GetObservatories', {'name': 'one', 'search': 'HAWAII'}, ['Observatory One']),
            ('observatories', 'GetObservatories', {'name': 'hawaii'}, []),
            ('observatories', 'GetObservatories', {'name': 'one', 'search': 'other'}, []),
            ('observatories', 'GetObservatories', {'name': '😀'}, []),
        )
        for endpoint, rule, params, names in cases:
            with self.subTest(endpoint=endpoint, params=params):
                get = self.client.get(f'/api/v1/{endpoint}/', params)
                self.assertEqual(get.status_code, 200)
                results = get.json()['results']
                field = 'name' if endpoint == 'observers' else 'observatory'
                self.assertEqual([item[field] for item in results], names)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': rule, 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], results)
                self.assertEqual(post.json()['params'], params)

    def test_observer_name_rejects_more_than_64_characters(self):
        self.client.defaults['REMOTE_ADDR'] = '192.0.2.16'
        params = {'name': 'x' * 65}
        self.assertEqual(self.client.get('/api/v1/observers/', params).status_code, 400)
        response = self.client.post('/api/v1/evaluate/', {
            'rule': 'GetObservers', 'parameters': params,
        }, content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_catalog_pagination_projection_and_optional_slashes(self):
        for endpoint in ('networks', 'subnets', 'observatories', 'observers'):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(f'/api/v1/{endpoint}', {'limit': 1, 'offset': 1})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.json()['results']), 1)
                self.assertEqual(self.client.get(f'/api/v1/{endpoint}/', {'limit': 0}).status_code, 400)
                self.assertEqual(self.client.get(f'/api/v1/{endpoint}/', {'offset': -1}).status_code, 400)
                self.assertEqual(self.client.get(f'/api/v1/{endpoint}/', {'fields': ''}).status_code, 400)
                self.assertEqual(self.client.get(f'/api/v1/{endpoint}/', {'fields': 'missing'}).status_code, 400)
        for endpoint in ('networks', 'subnets', 'observatories'):
            response = self.client.get(f'/api/v1/{endpoint}/', {'fields': 'name' if endpoint != 'observatories' else 'system'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(set(response.json()['results'][0]), {'id', 'name' if endpoint != 'observatories' else 'system'})
        response = self.client.get('/api/v1/observers/', {'fields': 'name'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()['results'][0]), {'name'})

    def test_evaluate_catalog_rules_match_get_results_and_contract(self):
        self.client.defaults['REMOTE_ADDR'] = '192.0.2.10'
        cases = (
            ('GetNetworks', 'networks', {'limit': '1', 'offset': '1', 'fields': 'name'}),
            ('GetSubnets', 'subnets', {'network': 'AMAT', 'limit': '1'}),
            ('GetObservatories', 'observatories', {'search': 'hawaii'}),
            ('GetObservers', 'observers', {'search': 'ali', 'fields': 'name'}),
        )
        spec = json.loads(SPEC_PATH.read_text())
        schema = spec['paths']['/evaluate/']['post']['responses']['200']['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
        for rule, endpoint, params in cases:
            with self.subTest(rule=rule):
                expected = self.client.get(f'/api/v1/{endpoint}/', params).json()['results']
                response = self.client.post('/api/v1/evaluate/', {
                    'rule': rule, 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {
                    'rule': rule, 'status': 'success', 'count': str(len(expected)),
                    'params': params, 'items': expected,
                })
                self.assertTrue(validator.is_valid(response.json()))

    def test_evaluate_rejects_invalid_bodies_and_get_parameters(self):
        self.client.defaults['REMOTE_ADDR'] = '192.0.2.11'
        bodies = (
            [], {}, {'rule': 'Unknown', 'parameters': {}},
            {'rule': 'GetObservers', 'parameters': []},
            {'rule': 'GetObservers', 'parameters': {'search': 7}},
            {'rule': 'GetObservers', 'parameters': {'unknown': 'Alice'}},
            {'rule': 'GetObservers', 'parameters': {}, 'extra': 'value'},
            {'rule': 'GetObservers', 'parameters': {'limit': '101'}},
            {'rule': 'GetObservers', 'parameters': {'offset': '-1'}},
            {'rule': 'GetObservers', 'parameters': {'fields': 'unknown'}},
        )
        for body in bodies:
            with self.subTest(body=body):
                response = self.client.post('/api/v1/evaluate/', body, content_type='application/json')
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['error']['code'], 'invalid_parameter')

    def test_evaluate_accepts_cors_and_counts_once_against_throttle(self):
        self.client.defaults['REMOTE_ADDR'] = '192.0.2.12'
        cache.clear()
        self.addCleanup(cache.clear)
        preflight = self.client.options('/api/v1/evaluate/', HTTP_ORIGIN='https://example.org',
                                        HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST')
        self.assertIn('POST', preflight['Access-Control-Allow-Methods'])
        response = self.client.post('/api/v1/evaluate', {
            'rule': 'GetObservers', 'parameters': {},
        }, content_type='application/json', HTTP_ORIGIN='https://example.org')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Access-Control-Allow-Origin'], '*')
        self.assertEqual(response['X-RateLimit-Remaining'], '99')

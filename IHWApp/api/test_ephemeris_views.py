from datetime import date

from django.db import connection
from django.test import TransactionTestCase

from core.models import IhwEphemeris, IhwFiles, IhwNetwork, IhwSubnet
from .contract_testing import assert_matches_contract


class EphemerisAPITests(TransactionTestCase):
    models = (IhwNetwork, IhwSubnet, IhwFiles, IhwEphemeris)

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
        network = IhwNetwork.objects.create(netnum=1, discipline='LSPN', name='Large Scale')
        subnet = IhwSubnet.objects.create(subnet='LSPN', discipline=network)
        archive_file = IhwFiles.objects.create(
            filename='ephem.dat', subnet=subnet, type='TABLE',
            arch_ver='1', digest='a' * 32, filesize=10,
        )
        for comet, day, hour, distance in (
            ('Halley', 1, 0, 1.0), ('Halley', 2, 0, 1.1),
            ('Halley', 2, 12, 1.2), ('Halley', 3, 0, 1.3),
            ('GZ', 2, 6, 2.0), ('Crommelin', 2, 18, 3.0),
        ):
            IhwEphemeris.objects.create(
                fileid=archive_file, comet=comet, date=date(1986, 1, day),
                hour=hour, r=distance,
            )

    def test_list_defaults_to_halley_and_includes_date_boundaries(self):
        response = assert_matches_contract(
            self, '/api/v1/ephemeris/?start_date=1986-01-02&end_date=1986-01-03',
            '/ephemeris/', 200,
        )
        self.assertEqual(
            [(row['date'], row['hour'], row['comet']) for row in response.json()['results']],
            [('1986-01-02', 0.0, 'Halley'), ('1986-01-02', 12.0, 'Halley'),
             ('1986-01-03', 0.0, 'Halley')],
        )

    def test_list_filters_comet_and_paginates(self):
        response = self.client.get('/api/v1/ephemeris', {'comet': 'GZ'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([(row['comet'], row['r']) for row in response.json()['results']], [('GZ', 2.0)])
        response = self.client.get('/api/v1/ephemeris/', {'limit': 1, 'offset': 1, 'fields': 'date,r'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 4)
        self.assertEqual(response.json()['results'], [{'date': '1986-01-02', 'r': 1.1}])
        self.assertIsNotNone(response.json()['next'])

    def test_evaluate_ephemeris_matches_get_slice(self):
        self.client.defaults['REMOTE_ADDR'] = '192.0.2.13'
        params = {'limit': '1', 'offset': '1', 'fields': 'date,r'}
        expected = self.client.get('/api/v1/ephemeris/', params).json()['results']
        response = self.client.post('/api/v1/evaluate/', {
            'rule': 'GetEphemeris', 'parameters': params,
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['items'], expected)
        self.assertEqual(response.json()['count'], '1')
        self.assertEqual(response.json()['params'], params)

    def test_list_rejects_invalid_filters(self):
        for query in (
            'start_date=not-a-date', 'end_date=1986-02-30',
            'start_date=', 'end_date=19860102',
            'start_date=1986-01-03&end_date=1986-01-01',
            'comet=Unknown', 'comet=', 'limit=0', 'offset=-1', 'fields=unknown', 'fields=',
        ):
            with self.subTest(query=query):
                assert_matches_contract(self, f'/api/v1/ephemeris/?{query}', '/ephemeris/', 400)

    def test_single_date_returns_all_matching_rows(self):
        response = assert_matches_contract(
            self, '/api/v1/ephemeris/1986-01-02/', '/ephemeris/{date}/', 200,
        )
        self.assertEqual(
            [(row['comet'], row['hour']) for row in response.json()],
            [('Halley', 0.0), ('GZ', 6.0), ('Halley', 12.0), ('Crommelin', 18.0)],
        )
        self.assertEqual(self.client.get('/api/v1/ephemeris/1986-01-02').status_code, 200)

    def test_missing_and_invalid_single_dates_return_not_found(self):
        for value in ('1986-01-04', '1986-02-30', 'not-a-date', '19860102'):
            with self.subTest(value=value):
                response = self.client.get(f'/api/v1/ephemeris/{value}/')
                self.assertEqual(response.status_code, 404)
                self.assertTrue(response['Content-Type'].startswith('application/json'))
                assert_matches_contract(
                    self, f'/api/v1/ephemeris/{value}/', '/ephemeris/{date}/', 404,
                )

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import jsonschema_rs
from django.db import connection
from django.test import RequestFactory, TransactionTestCase, override_settings

from core.models import (
    IdxMetaAmvis,
    IdxMetaCommon,
    IhwEphemeris,
    IhwFileFilepath,
    IhwFiles,
    IhwFilepath,
    IhwNetwork,
    IhwSubnet,
)
from search.views import SearchResultsView


SPEC_PATH = Path(__file__).parent / 'openapi' / 'v1' / 'bundled' / 'openapi.json'


class ObservationAPITests(TransactionTestCase):
    models = (
        IhwNetwork,
        IhwSubnet,
        IhwFiles,
        IhwFilepath,
        IhwFileFilepath,
        IhwEphemeris,
        IdxMetaCommon,
        IdxMetaAmvis,
    )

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
        IdxMetaAmvis.objects.all().delete()
        IdxMetaCommon.objects.all().delete()
        IhwEphemeris.objects.all().delete()
        IhwFileFilepath.objects.all().delete()
        IhwFiles.objects.all().delete()
        IhwFilepath.objects.all().delete()
        IhwSubnet.objects.all().delete()
        IhwNetwork.objects.all().delete()

        self.network = IhwNetwork.objects.create(
            id=1,
            netnum=1,
            discipline='AMAT',
            name='Amateur',
        )
        self.subnet = IhwSubnet.objects.create(
            subnet='AMV',
            subnet_name='Visual',
            discipline=self.network,
        )
        self.archive_file = IhwFiles.objects.create(
            fileid=1,
            filename='observation.fit',
            subnet=self.subnet,
            type='FITS',
            arch_ver='1',
            digest='a' * 32,
            filesize=123,
        )
        self.observation = IdxMetaCommon.objects.create(
            network=self.network,
            date_obs=datetime(1985, 12, 7, 3, 15, tzinfo=timezone.utc),
            net_num=7,
            syscode='SYS01',
            observer='Test Observer',
            note_flag=1,
            note='Test note',
            object='Halley',
            idxfileid=self.archive_file,
            linenum=10,
        )
        self.fileless_observation = IdxMetaCommon.objects.create(
            network=self.network,
            date_obs=datetime(1985, 12, 8, 3, 15, tzinfo=timezone.utc),
            net_num=8,
            syscode='SYS02',
            observer='No File',
            note_flag=0,
            object='Halley',
            idxfileid=None,
            linenum=11,
        )

    def test_list_exposes_only_file_backed_observations(self):
        response = self.client.get('/api/v1/observations/', HTTP_HOST='localhost')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 1)
        result = response.json()['results'][0]
        self.assertEqual(result['id'], self.observation.pk)
        self.assertEqual(result['network'], {
            'id': self.network.pk,
            'code': 'AMAT',
            'name': 'Amateur',
        })
        self.assertEqual(result['subnet'], {'code': 'AMV', 'name': 'Visual'})
        self.assertEqual(result['file_id'], self.archive_file.pk)
        self.assertEqual(result['file_type'], 'FITS')
        self.assertIsNone(result['solar_distance'])

    def test_cors_allows_get_and_options_on_api_only(self):
        response = self.client.get(
            '/api/v1/observations/', HTTP_ORIGIN='https://example.org'
        )
        self.assertEqual(response['Access-Control-Allow-Origin'], '*')

        preflight = self.client.options(
            '/api/v1/observations/',
            HTTP_ORIGIN='https://example.org',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET',
        )
        self.assertEqual(preflight['Access-Control-Allow-Methods'], 'GET, OPTIONS')

        html = self.client.get('/search/', HTTP_ORIGIN='https://example.org')
        self.assertNotIn('Access-Control-Allow-Origin', html)

    def test_api_get_routes_accept_optional_trailing_slashes(self):
        IdxMetaAmvis.objects.create(
            meta_common=self.observation,
            magnitude=Decimal('5.1'),
        )
        IhwEphemeris.objects.create(
            comet='Halley',
            fileid=self.archive_file,
            date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )
        routes = (
            '/api/v1/observations',
            f'/api/v1/observations/{self.observation.pk}',
            f'/api/v1/observations/{self.observation.pk}/metadata',
            f'/api/v1/observations/{self.observation.pk}/ephemeris',
            f'/api/v1/observations/{self.observation.pk}/file',
            '/api/v1/openapi.yaml',
            '/api/v1/openapi.json',
            '/api/v1/docs',
            '/api/v1/redoc',
        )

        for route in routes:
            for url in (route, f'{route}/'):
                with self.subTest(url=url):
                    response = self.client.get(url, HTTP_HOST='localhost')
                    self.assertEqual(response.status_code, 200)

    def test_list_applies_contract_observation_filters(self):
        IhwEphemeris.objects.create(
            comet='Halley',
            fileid=self.archive_file,
            date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )
        matching_filters = {
            'start_date': '1985-12-07',
            'end_date': '1985-12-07',
            'network': 'AMAT',
            'subnet': 'AMV',
            'observer': 'test observer',
            'min_solar_distance': '1.0',
            'max_solar_distance': '1.5',
            'file_type': 'fits',
        }
        response = self.client.get(
            '/api/v1/observations/',
            matching_filters,
            HTTP_HOST='localhost',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 1)

        nonmatching_filters = (
            {'start_date': '1985-12-08'},
            {'end_date': '1985-12-06'},
            {'network': 'UNKNOWN'},
            {'subnet': 'AMDR'},
            {'observer': 'missing observer'},
            {'min_solar_distance': '2.0'},
            {'max_solar_distance': '1.0'},
            {'file_type': 'PDS'},
        )
        for filters in nonmatching_filters:
            with self.subTest(filters=filters):
                response = self.client.get(
                    '/api/v1/observations/',
                    filters,
                    HTTP_HOST='localhost',
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], 0)

    def test_list_rejects_malformed_network_filter(self):
        response = self.client.get(
            '/api/v1/observations/',
            {'network': 'not-an-id'},
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 400)
        error = response.json().get('error', {})
        self.assertEqual(error.get('code'), 'invalid_parameter')
        self.assertEqual(error.get('status'), 400)
        self.assertIsInstance(error.get('message'), str)

    def test_list_filters_by_network_discipline_code(self):
        network = IhwNetwork.objects.create(
            id=2,
            netnum=2,
            discipline='LSPN',
            name='Large-Scale Phenomena',
        )
        subnet = IhwSubnet.objects.create(
            subnet='LSPN',
            subnet_name='Large-Scale Phenomena',
            discipline=network,
        )
        archive_file = IhwFiles.objects.create(
            fileid=2,
            filename='large-scale.fit',
            subnet=subnet,
            type='FITS',
            arch_ver='1',
            digest='b' * 32,
            filesize=456,
        )
        observation = IdxMetaCommon.objects.create(
            network=network,
            date_obs=datetime(1986, 1, 1, tzinfo=timezone.utc),
            net_num=2,
            syscode='LSPN01',
            observer='Network Code Test',
            note_flag=0,
            object='Halley',
            idxfileid=archive_file,
            linenum=1,
        )

        response = self.client.get(
            '/api/v1/observations/',
            {'network': 'LSPN'},
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 1)
        self.assertEqual(response.json()['results'][0]['id'], observation.pk)

    def test_list_applies_ordering_and_rejects_unsupported_fields(self):
        IdxMetaCommon.objects.create(
            network=self.network,
            date_obs=datetime(1985, 12, 6, tzinfo=timezone.utc),
            net_num=9,
            syscode='SYS03',
            observer='Alpha',
            note_flag=0,
            object='Halley',
            idxfileid=self.archive_file,
            linenum=12,
        )
        IdxMetaCommon.objects.create(
            network=self.network,
            date_obs=datetime(1985, 12, 9, tzinfo=timezone.utc),
            net_num=10,
            syscode='SYS04',
            observer='Zulu',
            note_flag=0,
            object='Halley',
            idxfileid=self.archive_file,
            linenum=13,
        )

        response = self.client.get(
            '/api/v1/observations/',
            {'ordering': 'observer'},
            HTTP_HOST='localhost',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item['observer'] for item in response.json()['results']],
            ['Alpha', 'Test Observer', 'Zulu'],
        )

        response = self.client.get(
            '/api/v1/observations/',
            {'ordering': 'unsupported'},
            HTTP_HOST='localhost',
        )
        self.assertEqual(response.status_code, 400)

    def test_list_supports_limit_offset_pagination(self):
        for linenum, observer in ((12, 'Second'), (13, 'Third')):
            IdxMetaCommon.objects.create(
                network=self.network,
                date_obs=datetime(1985, 12, linenum - 5, tzinfo=timezone.utc),
                net_num=linenum,
                syscode=f'SYS{linenum}',
                observer=observer,
                note_flag=0,
                object='Halley',
                idxfileid=self.archive_file,
                linenum=linenum,
            )

        response = self.client.get(
            '/api/v1/observations/',
            {'limit': 1, 'offset': 1},
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 3)
        self.assertEqual(len(response.json()['results']), 1)
        self.assertIsNotNone(response.json()['next'])
        self.assertIsNotNone(response.json()['previous'])

    def test_shared_observation_queryset_applies_common_search_filters(self):
        from core.observation_queries import get_observation_queryset

        IhwEphemeris.objects.create(
            comet='Halley',
            fileid=self.archive_file,
            date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )

        observations = get_observation_queryset(
            start_date=date(1985, 12, 7),
            end_date=date(1985, 12, 7),
            network_ids=[self.network.pk],
            observer='test observer',
            min_solar_distance=1.0,
            max_solar_distance=1.5,
        )

        self.assertEqual(list(observations.values_list('pk', flat=True)), [
            self.observation.pk,
        ])

    def test_html_search_retains_its_existing_filter_parameter_names(self):
        IhwEphemeris.objects.create(
            comet='Halley',
            fileid=self.archive_file,
            date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )
        request = RequestFactory().get(
            '/search/results/',
            {
                'start_date': '1985-12-07',
                'end_date': '1985-12-07',
                'networks': str(self.network.pk),
                'observer': 'test observer',
                'min_solar_dist': '1.0',
                'max_solar_dist': '1.5',
            },
        )
        view = SearchResultsView()
        view.setup(request)

        observations = view.get_base_queryset()

        self.assertEqual(list(observations.values_list('pk', flat=True)), [
            self.observation.pk,
        ])

    def test_api_and_html_search_return_the_same_observations(self):
        IhwEphemeris.objects.create(
            comet='Halley',
            fileid=self.archive_file,
            date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )
        api = self.client.get(
            '/api/v1/observations/',
            {
                'start_date': '1985-12-07',
                'end_date': '1985-12-08',
                'network': 'AMAT',
                'observer': 'test',
                'min_solar_distance': '1.0',
                'max_solar_distance': '1.5',
            },
            HTTP_HOST='localhost',
        )
        request = RequestFactory().get('/search/results/', {
            'start_date': '1985-12-07',
            'end_date': '1985-12-08',
            'networks': str(self.network.pk),
            'observer': 'test',
            'min_solar_dist': '1.0',
            'max_solar_dist': '1.5',
        })
        view = SearchResultsView()
        view.setup(request)

        self.assertEqual(api.status_code, 200)
        self.assertEqual(
            sorted(r['id'] for r in api.json()['results']),
            sorted(view.get_base_queryset().values_list('pk', flat=True)),
        )

    def test_detail_returns_common_observation_fields(self):
        response = self.client.get(
            f'/api/v1/observations/{self.observation.pk}/',
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['note'], 'Test note')
        self.assertEqual(response.json()['linenum'], 10)

    def test_fileless_observation_is_not_found_by_id(self):
        response = self.client.get(
            f'/api/v1/observations/{self.fileless_observation.pk}/',
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 404)
        error = response.json().get('error', {})
        self.assertEqual(error.get('code'), 'not_found')
        self.assertEqual(error.get('status'), 404)

    def test_metadata_returns_discipline_fields_without_internal_keys(self):
        IdxMetaAmvis.objects.create(
            meta_common=self.observation,
            magnitude=Decimal('5.1'),
        )

        response = self.client.get(
            f'/api/v1/observations/{self.observation.pk}/metadata/',
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['observation_id'], self.observation.pk)
        self.assertEqual(response.json()['table'], 'idx_meta_amvis')
        self.assertEqual(response.json()['fields']['magnitude'], 5.1)
        self.assertNotIn('id', response.json()['fields'])
        self.assertNotIn('meta_common_id', response.json()['fields'])

    def test_metadata_returns_not_found_when_discipline_row_is_missing(self):
        response = self.client.get(
            f'/api/v1/observations/{self.observation.pk}/metadata/',
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 404)
        error = response.json().get('error', {})
        self.assertEqual(error.get('code'), 'not_found')
        self.assertEqual(error.get('status'), 404)

    def test_observation_ephemeris_is_matched_by_date(self):
        IhwEphemeris.objects.create(
            comet='Halley',
            fileid=self.archive_file,
            date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )

        response = self.client.get(
            f'/api/v1/observations/{self.observation.pk}/ephemeris/',
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['date'], '1985-12-07')
        self.assertEqual(response.json()['r'], 1.25)

    def test_observation_ephemeris_returns_not_found_when_date_is_missing(self):
        response = self.client.get(
            f'/api/v1/observations/{self.observation.pk}/ephemeris/',
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 404)
        error = response.json().get('error', {})
        self.assertEqual(error.get('code'), 'not_found')
        self.assertEqual(error.get('status'), 404)

    @override_settings(IHW_ARCHIVE_ROOT='/path/that/does/not/exist')
    def test_file_endpoint_returns_file_record_and_unavailable_archive_status(self):
        response = self.client.get(
            f'/api/v1/observations/{self.observation.pk}/file/',
            HTTP_HOST='localhost',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['id'], self.archive_file.pk)
        self.assertEqual(response.json()['filename'], 'observation.fit')
        self.assertFalse(response.json()['archive_available'])
        self.assertIsNone(response.json()['has_fits_header'])
        self.assertIsNone(response.json()['has_pds_label'])

    def test_file_endpoint_reports_present_archive_sidecars(self):
        directory = IhwFilepath.objects.create(dirpath='records')
        IhwFileFilepath.objects.create(
            fileid=self.archive_file,
            filepathid=directory,
        )
        with TemporaryDirectory() as archive_root:
            record_directory = Path(archive_root) / 'records'
            record_directory.mkdir()
            (record_directory / 'observation.fit').touch()
            (record_directory / 'observation.lbl').touch()

            with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                response = self.client.get(
                    f'/api/v1/observations/{self.observation.pk}/file/',
                    HTTP_HOST='localhost',
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['path'], 'records/observation.fit')
        self.assertTrue(response.json()['archive_available'])
        self.assertTrue(response.json()['has_fits_header'])
        self.assertTrue(response.json()['has_pds_label'])

    def test_file_link_table_allows_multiple_paths_for_one_file(self):
        first_path = IhwFilepath.objects.create(dirpath='records/first')
        second_path = IhwFilepath.objects.create(dirpath='records/second')
        IhwFileFilepath.objects.create(
            fileid=self.archive_file,
            filepathid=first_path,
        )
        IhwFileFilepath.objects.create(
            fileid=self.archive_file,
            filepathid=second_path,
        )

        paths = IhwFileFilepath.objects.filter(
            fileid=self.archive_file,
        ).order_by('filepathid_id')

        self.assertEqual(list(paths.values_list('filepathid__dirpath', flat=True)), [
            'records/first',
            'records/second',
        ])

    def assert_matches_contract(self, url, template, status):
        spec = json.loads(SPEC_PATH.read_text())
        response = self.client.get(url, HTTP_HOST='localhost')
        self.assertEqual(response.status_code, status)

        declared = spec['paths'][template]['get']['responses'][str(status)]
        if '$ref' in declared:
            declared = spec['components']['responses'][declared['$ref'].split('/')[-1]]
        schema = declared['content']['application/json']['schema']
        validator = jsonschema_rs.validator_for(
            {**schema, 'components': spec['components']}
        )
        errors = [str(error) for error in validator.iter_errors(response.json())]
        self.assertEqual(errors, [], url)

    def test_implemented_operations_match_openapi_responses(self):
        IdxMetaAmvis.objects.create(
            meta_common=self.observation, magnitude=Decimal('5.1'),
        )
        IhwEphemeris.objects.create(
            comet='Halley',
            fileid=self.archive_file,
            date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )
        base = '/api/v1/observations/'
        pk = self.observation.pk
        cases = [
            (base, '/observations/', 200),
            (f'{base}?ordering=bogus', '/observations/', 400),
            (f'{base}{pk}/', '/observations/{id}/', 200),
            (f'{base}{self.fileless_observation.pk}/', '/observations/{id}/', 404),
            (f'{base}{pk}/metadata/', '/observations/{id}/metadata/', 200),
            (f'{base}{pk}/ephemeris/', '/observations/{id}/ephemeris/', 200),
            (f'{base}{pk}/file/', '/observations/{id}/file/', 200),
        ]
        for url, template, status in cases:
            with self.subTest(url=url):
                self.assert_matches_contract(url, template, status)

import csv
from datetime import date, datetime, timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.db import connection
from django.core.cache import cache
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext

from core.models import (
    IdxMetaAmvis,
    IdxMetaAstrom,
    IdxMetaCommon,
    IhwEphemeris,
    IhwFileFilepath,
    IhwFiles,
    IhwFilepath,
    IhwNetwork,
    IhwSubnet,
)
from search.views import SearchResultsView

from .contract_testing import assert_matches_contract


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
        IdxMetaAstrom,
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
        cache.clear()
        IdxMetaAmvis.objects.all().delete()
        IdxMetaAstrom.objects.all().delete()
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

    def create_archive_record_path(self, archive_root):
        directory = IhwFilepath.objects.create(dirpath='records')
        IhwFileFilepath.objects.create(
            fileid=self.archive_file,
            filepathid=directory,
        )
        record_directory = Path(archive_root) / 'records'
        record_directory.mkdir()
        return record_directory / 'observation'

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

    def test_evaluate_observations_matches_get_filters_and_expansion(self):
        self.client.defaults['REMOTE_ADDR'] = '192.0.2.14'
        params = {
            'observer': 'Test', 'start_date': '1985-12-01',
            'network': 'AMAT', 'expand': 'ephemeris', 'limit': '1',
        }
        expected = self.client.get('/api/v1/observations/', params).json()['results']
        response = self.client.post('/api/v1/evaluate/', {
            'rule': 'GetObservations', 'parameters': params,
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            'rule': 'GetObservations', 'status': 'success', 'count': '1',
            'params': params, 'items': expected,
        })
        self.assertEqual(expected[0]['id'], self.observation.pk)

    def test_ephemeris_position_filters_wrap_ra_and_match_one_row(self):
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.archive_file, date=date(1985, 12, 7),
            ra=355, decl=60,
        )
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.archive_file, date=date(1985, 12, 7),
            ra=180, decl=0,
        )
        params = {
            'min_ra': '350', 'max_ra': '10', 'min_decl': '-5',
            'max_decl': '5', 'expand': 'ephemeris',
        }
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)

        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.archive_file, date=date(1985, 12, 7),
            ra=5, decl=0,
        )
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual([item['id'] for item in response.json()['results']], [self.observation.pk])
        self.assertEqual(response.json()['results'][0]['ephemeris']['ra'], 5)
        self.assertEqual(response.json()['results'][0]['ephemeris']['decl'], 0)
        post = self.client.post(
            '/api/v1/evaluate/', {'rule': 'GetObservations', 'parameters': params},
            content_type='application/json',
        )
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()['items'], response.json()['results'])

    def test_ephemeris_position_bounds_are_validated(self):
        for params in (
            {'min_ra': '-1'}, {'max_ra': '360'}, {'min_decl': '-91'},
            {'max_decl': '91'}, {'min_decl': '5', 'max_decl': '-5'},
            {'min_ra': 'nan'}, {'max_decl': 'inf'},
        ):
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 400)

    def test_observation_common_identifiers_filter_get_and_evaluate(self):
        params = {
            'syscode': 'sys01', 'object': 'all', 'net_num': '7',
            'file_id': str(self.archive_file.pk), 'filename': 'ERVATION',
        }
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.json()['results']], [self.observation.pk])
        post = self.client.post(
            '/api/v1/evaluate/', {'rule': 'GetObservations', 'parameters': params},
            content_type='application/json',
        )
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()['items'], response.json()['results'])
        response = self.client.get('/api/v1/observations/', {'filename': 'not-present'})
        self.assertEqual(response.json()['count'], 0)

    def test_out_of_range_file_id_returns_no_observations(self):
        response = self.client.get('/api/v1/observations/', {'file_id': '9223372036854775808'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)

    def test_astrometry_filters_use_measured_metadata_on_astr_subnet(self):
        subnet = IhwSubnet.objects.create(subnet='ASTR', subnet_name='Astrometry', discipline=self.network)
        archive_file = IhwFiles.objects.create(
            filename='astrom.fit', subnet=subnet, type='FITS',
            arch_ver='1', digest='b' * 32, filesize=10,
        )
        observation = IdxMetaCommon.objects.create(
            network=self.network, date_obs=datetime(1986, 1, 1, tzinfo=timezone.utc),
            net_num=1, syscode='ASTR', observer='Astrometrist', note_flag=0,
            object='Halley', idxfileid=archive_file, linenum=1,
        )
        IdxMetaAstrom.objects.create(
            meta_common=observation, jd=1, ra_reported=1, dec_reported=2,
            ra=355, decl=2, ra_rms=0, dec_rms=0, lon_obs=0, lat_obs=0,
            obs_code='A', mag_total=7, acceptance_flag='A', image_quality='G',
        )
        params = {
            'astrom_min_ra': '350', 'astrom_max_ra': '10',
            'astrom_min_decl': '0', 'astrom_max_decl': '5',
            'astrom_min_magnitude': '6', 'astrom_max_magnitude': '8',
            'astrom_acceptance': 'A', 'astrom_image_quality': 'G',
        }
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.json()['results']], [observation.pk])
        post = self.client.post(
            '/api/v1/evaluate/', {'rule': 'GetObservations', 'parameters': params},
            content_type='application/json',
        )
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()['items'], response.json()['results'])
        expanded = self.client.get('/api/v1/observations/', {
            'astrom_acceptance': 'A', 'expand': 'metadata',
        })
        self.assertEqual(expanded.json()['results'][0]['metadata']['table'], 'idx_meta_astrom')
        response = self.client.get('/api/v1/observations/', {'astrom_acceptance': 'D'})
        self.assertEqual(response.json()['count'], 0)

    def test_astrometry_filter_validation(self):
        for params in (
            {'astrom_min_ra': '360'}, {'astrom_max_decl': '91'},
            {'astrom_min_decl': '5', 'astrom_max_decl': '-5'},
            {'astrom_min_magnitude': '8', 'astrom_max_magnitude': '7'},
            {'astrom_acceptance': 'Z'}, {'astrom_max_magnitude': 'nan'},
        ):
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 400)

    def test_csv_export_streams_filtered_observations_without_pagination(self):
        second = IdxMetaCommon.objects.create(
            network=self.network,
            date_obs=datetime(1985, 12, 8, 3, 15, tzinfo=timezone.utc),
            net_num=9,
            syscode='SYS03',
            observer='Test Observer Two',
            note_flag=0,
            object='Halley',
            idxfileid=self.archive_file,
            linenum=12,
        )

        response = self.client.get(
            '/api/v1/observations/?observer=Test&limit=1&ordering=date_obs',
            HTTP_HOST='localhost',
            HTTP_ACCEPT='text/csv',
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.streaming)
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
        self.assertEqual(
            response['Content-Disposition'],
            'attachment; filename="observations.csv"',
        )
        body = b''.join(response.streaming_content).decode()
        self.assertEqual(
            body,
            'id,date_obs,network_code,network_name,subnet_code,subnet_name,observer,'
            'syscode,object,net_num,file_id,file_type,solar_distance\r\n'
            f'{self.observation.pk},1985-12-07T03:15:00+00:00,AMAT,Amateur,AMV,Visual,'
            f'Test Observer,SYS01,Halley,7,{self.archive_file.pk},FITS,\r\n'
            f'{second.pk},1985-12-08T03:15:00+00:00,AMAT,Amateur,AMV,Visual,'
            f'Test Observer Two,SYS03,Halley,9,{self.archive_file.pk},FITS,\r\n',
        )

    def test_csv_export_reads_related_fields_without_per_row_queries(self):
        for number in range(8):
            IdxMetaCommon.objects.create(
                network=self.network,
                date_obs=datetime(1985, 12, 9 + number, 3, 15, tzinfo=timezone.utc),
                net_num=20 + number,
                syscode='SYS03',
                observer=f'Observer {number}',
                note_flag=0,
                object='Halley',
                idxfileid=self.archive_file,
                linenum=20 + number,
            )

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                '/api/v1/observations/',
                HTTP_HOST='localhost',
                HTTP_ACCEPT='text/csv',
            )
            body = b''.join(response.streaming_content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body.count(b'\r\n'), 10)
        self.assertEqual(len(queries), 1)

    def test_csv_export_escapes_spreadsheet_formulas_in_text_cells(self):
        self.observation.observer = ' =1+1'
        self.observation.save(update_fields=['observer'])

        response = self.client.get(
            '/api/v1/observations/',
            HTTP_HOST='localhost',
            HTTP_ACCEPT='text/csv',
        )
        rows = list(csv.reader(StringIO(b''.join(response.streaming_content).decode())))

        self.assertEqual(rows[1][6], "' =1+1")

    def test_csv_export_rejects_json_projection_parameters_as_json_errors(self):
        for parameter in ('fields=observer', 'expand=file'):
            with self.subTest(parameter=parameter):
                response = self.client.get(
                    f'/api/v1/observations/?{parameter}',
                    HTTP_HOST='localhost',
                    HTTP_ACCEPT='text/csv',
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response['Content-Type'], 'application/json')
                self.assertEqual(response.json()['error']['code'], 'invalid_parameter')

    def test_observation_fields_project_list_and_detail(self):
        cases = (
            ('/api/v1/observations/?fields=observer', '/observations/', True),
            (
                f'/api/v1/observations/{self.observation.pk}/?fields=observer',
                '/observations/{id}/',
                False,
            ),
        )
        for url, template, is_list in cases:
            with self.subTest(url=url):
                response = assert_matches_contract(self, url, template, 200)
                data = response.json()
                item = data['results'][0] if is_list else data
                self.assertEqual(item, {
                    'id': self.observation.pk,
                    'observer': 'Test Observer',
                })
                if is_list:
                    self.assertEqual(data['count'], 1)

    def test_observation_fields_and_expand_reject_invalid_names(self):
        routes = (
            '/api/v1/observations/',
            f'/api/v1/observations/{self.observation.pk}/',
        )
        for route in routes:
            for query in ('fields=bogus', 'fields=', 'fields=id,', 'expand=bogus', 'expand='):
                with self.subTest(route=route, query=query):
                    response = self.client.get(f'{route}?{query}', HTTP_HOST='localhost')
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json()['error']['code'], 'invalid_parameter')

    def test_observation_empty_date_filters_are_rejected(self):
        for field in ('start_date', 'end_date'):
            with self.subTest(field=field):
                response = self.client.get(
                    '/api/v1/observations/', {field: ''}, HTTP_HOST='localhost',
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['error']['code'], 'invalid_parameter')

    def test_observation_invalid_pagination_is_rejected(self):
        for params in ({'offset': '-1'}, {'limit': '0'}, {'limit': '101'}):
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params, HTTP_HOST='localhost')
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['error']['code'], 'invalid_parameter')

    def test_observatory_search_for_supplementary_characters_returns_no_matches(self):
        response = self.client.get(
            '/api/v1/observatories/', {'search': '\U0001f600'}, HTTP_HOST='localhost',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)

    def test_supplementary_characters_in_codes_do_not_cause_database_errors(self):
        cases = (
            ({'network': 'AMAT,\U0001f600'}, 1),
            ({'network': '\U0001f600'}, 0),
            ({'subnet': '\U0001f600'}, 0),
        )
        for params, count in cases:
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params, HTTP_HOST='localhost')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], count)
        response = self.client.get(
            '/api/v1/subnets/', {'network': 'AMAT,\U0001f600'}, HTTP_HOST='localhost',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 1)

    def test_invalid_resource_ids_return_json_not_found(self):
        routes = (
            '/api/v1/observations/invalid/',
            '/api/v1/observations/invalid/metadata/',
            '/api/v1/observations/invalid/ephemeris/',
            '/api/v1/observations/invalid/file/',
            '/api/v1/observations/invalid/fits-header/',
            '/api/v1/observations/invalid/pds-label/',
            '/api/v1/observatories/invalid/',
        )
        for route in routes:
            with self.subTest(route=route):
                response = self.client.get(route, HTTP_HOST='localhost')
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()['error']['code'], 'not_found')

    def test_observation_expand_includes_relations_and_nulls(self):
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.archive_file, date=date(1985, 12, 7),
            r=Decimal('1.25'),
        )
        IdxMetaAmvis.objects.create(
            meta_common=self.observation, magnitude=Decimal('5.1'),
        )
        second = IdxMetaCommon.objects.create(
            network=self.network,
            date_obs=datetime(1985, 12, 8, 3, 15, tzinfo=timezone.utc),
            net_num=9,
            syscode='SYS03',
            observer='Other Observer',
            note_flag=0,
            object='Halley',
            idxfileid=self.archive_file,
            linenum=12,
        )
        query = '?expand=metadata,ephemeris,file&ordering=date_obs'
        response = assert_matches_contract(
            self, f'/api/v1/observations/{query}', '/observations/', 200,
        )
        first_item, second_item = response.json()['results']
        self.assertEqual(first_item['id'], self.observation.pk)
        self.assertEqual(first_item['metadata']['fields']['magnitude'], 5.1)
        self.assertEqual(first_item['ephemeris']['r'], 1.25)
        self.assertEqual(first_item['file']['id'], self.archive_file.pk)
        self.assertEqual(second_item['id'], second.pk)
        self.assertIsNone(second_item['metadata'])
        self.assertIsNone(second_item['ephemeris'])
        self.assertEqual(second_item['file']['id'], self.archive_file.pk)

        detail = assert_matches_contract(
            self,
            f'/api/v1/observations/{self.observation.pk}/?expand=metadata,ephemeris,file',
            '/observations/{id}/',
            200,
        ).json()
        for name in ('metadata', 'ephemeris', 'file'):
            self.assertEqual(detail[name], first_item[name])

    def test_observation_fields_control_expanded_relations(self):
        for route, template in (
            ('/api/v1/observations/', '/observations/'),
            (f'/api/v1/observations/{self.observation.pk}/', '/observations/{id}/'),
        ):
            with self.subTest(route=route):
                response = assert_matches_contract(
                    self,
                    f'{route}?fields=observer,metadata&expand=metadata,ephemeris',
                    template,
                    200,
                )
                data = response.json()
                item = data['results'][0] if 'results' in data else data
                self.assertEqual(item, {
                    'id': self.observation.pk,
                    'observer': 'Test Observer',
                    'metadata': None,
                })

                response = self.client.get(
                    f'{route}?fields=metadata', HTTP_HOST='localhost',
                )
                data = response.json()
                item = data['results'][0] if 'results' in data else data
                self.assertEqual(item, {'id': self.observation.pk})

    def test_expanding_a_page_does_not_query_each_observation(self):
        for number in range(5):
            IdxMetaCommon.objects.create(
                network=self.network,
                date_obs=datetime(1985, 12, 7, 3, 15, tzinfo=timezone.utc),
                net_num=20 + number,
                syscode='SYS03',
                observer='Other Observer',
                note_flag=0,
                object='Halley',
                idxfileid=self.archive_file,
                linenum=20 + number,
            )
        with CaptureQueriesContext(connection) as one_query:
            response = self.client.get(
                '/api/v1/observations/?limit=1&expand=metadata,ephemeris,file',
                HTTP_HOST='localhost',
            )
        self.assertEqual(response.status_code, 200)
        with CaptureQueriesContext(connection) as page_queries:
            response = self.client.get(
                '/api/v1/observations/?limit=10&expand=metadata,ephemeris,file',
                HTTP_HOST='localhost',
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['results']), 6)
        self.assertLessEqual(len(page_queries), len(one_query) + 1)

    def test_expanded_file_matches_file_endpoint_with_multiple_paths(self):
        first_path = IhwFilepath.objects.create(dirpath='records/first')
        second_path = IhwFilepath.objects.create(dirpath='records/second')
        IhwFileFilepath.objects.create(fileid=self.archive_file, filepathid=second_path)
        IhwFileFilepath.objects.create(fileid=self.archive_file, filepathid=first_path)
        with TemporaryDirectory() as archive_root:
            path = Path(archive_root) / 'records' / 'first'
            path.mkdir(parents=True)
            (path / 'observation.lbl').touch()
            with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                expanded = self.client.get(
                    '/api/v1/observations/?expand=file',
                    HTTP_HOST='localhost',
                ).json()['results'][0]['file']
                direct = self.client.get(
                    f'/api/v1/observations/{self.observation.pk}/file/',
                    HTTP_HOST='localhost',
                ).json()
        self.assertEqual(expanded, direct)
        self.assertEqual(expanded['path'], 'records/first/observation.fit')
        self.assertTrue(expanded['has_pds_label'])

    def test_cors_allows_get_post_and_options_on_api_only(self):
        response = self.client.get(
            '/api/v1/observations/', HTTP_ORIGIN='https://example.org'
        )
        self.assertEqual(response['Access-Control-Allow-Origin'], '*')
        exposed_headers = response['Access-Control-Expose-Headers'].lower()
        for header in (
            'etag',
            'retry-after',
            'x-ratelimit-limit',
            'x-ratelimit-remaining',
            'x-ratelimit-reset',
        ):
            self.assertIn(header, exposed_headers)

        preflight = self.client.options(
            '/api/v1/observations/',
            HTTP_ORIGIN='https://example.org',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET',
        )
        self.assertEqual(preflight['Access-Control-Allow-Methods'], 'GET, POST, OPTIONS')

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

    def test_fits_header_returns_json_and_plain_text(self):
        cards = [
            'SIMPLE  =                    T'.ljust(80),
            'BITPIX  =                   16'.ljust(80),
            'END'.ljust(80),
        ]
        fits_content = ''.join(cards).ljust(2880).encode('ascii')

        with TemporaryDirectory() as archive_root:
            fits_path = self.create_archive_record_path(archive_root).with_suffix('.fit')
            fits_path.write_bytes(fits_content)
            with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                response = assert_matches_contract(
                    self,
                    f'/api/v1/observations/{self.observation.pk}/fits-header/',
                    '/observations/{id}/fits-header/',
                    200,
                )
                text_response = self.client.get(
                    f'/api/v1/observations/{self.observation.pk}/fits-header/',
                    HTTP_HOST='localhost',
                    HTTP_ACCEPT='text/plain',
                )

        self.assertEqual(response.json()['observation_id'], self.observation.pk)
        self.assertEqual(response.json()['file'], 'observation.fit')
        self.assertEqual(response.json()['total_cards'], 3)
        self.assertEqual(response.json()['cards'][0]['text'], 'SIMPLE  =                    T')
        self.assertEqual(response.json()['summary']['BITPIX'], '16')
        self.assertEqual(text_response.status_code, 200)
        self.assertTrue(text_response['Content-Type'].startswith('text/plain'))
        self.assertEqual(
            text_response.content.decode('utf-8').splitlines(),
            cards,
        )

    def test_pds_label_returns_json_and_plain_text(self):
        label = 'PDS_VERSION_ID = PDS3\nTARGET_NAME = HALLEY\nEND\n'

        with TemporaryDirectory() as archive_root:
            label_path = self.create_archive_record_path(archive_root).with_suffix('.lbl')
            label_path.write_text(label, encoding='ascii')
            with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                response = assert_matches_contract(
                    self,
                    f'/api/v1/observations/{self.observation.pk}/pds-label/',
                    '/observations/{id}/pds-label/',
                    200,
                )
                text_response = self.client.get(
                    f'/api/v1/observations/{self.observation.pk}/pds-label/',
                    HTTP_HOST='localhost',
                    HTTP_ACCEPT='text/plain',
                )

        self.assertEqual(response.json()['observation_id'], self.observation.pk)
        self.assertEqual(response.json()['file'], 'observation.lbl')
        self.assertEqual(response.json()['total_lines'], 3)
        self.assertEqual(response.json()['text'], label)
        self.assertEqual(text_response.status_code, 200)
        self.assertTrue(text_response['Content-Type'].startswith('text/plain'))
        self.assertEqual(text_response.content.decode('utf-8'), label)

    def test_fits_and_pds_endpoints_return_archive_unavailable(self):
        with override_settings(IHW_ARCHIVE_ROOT='/path/that/does/not/exist'):
            for endpoint in ('fits-header', 'pds-label'):
                response = assert_matches_contract(
                    self,
                    f'/api/v1/observations/{self.observation.pk}/{endpoint}/',
                    f'/observations/{{id}}/{endpoint}/',
                    503,
                )

                self.assertEqual(response.json()['error']['code'], 'archive_unavailable')

    def test_archive_routes_accept_optional_trailing_slashes(self):
        with override_settings(IHW_ARCHIVE_ROOT='/path/that/does/not/exist'):
            for endpoint in ('fits-header', 'pds-label'):
                route = f'/api/v1/observations/{self.observation.pk}/{endpoint}'
                for url in (route, f'{route}/'):
                    with self.subTest(url=url):
                        response = self.client.get(url, HTTP_HOST='localhost')
                        self.assertEqual(response.status_code, 503)

    def test_archive_errors_return_json_when_plain_text_is_requested(self):
        with override_settings(IHW_ARCHIVE_ROOT='/path/that/does/not/exist'):
            for endpoint in ('fits-header', 'pds-label'):
                with self.subTest(endpoint=endpoint):
                    response = self.client.get(
                        f'/api/v1/observations/{self.observation.pk}/{endpoint}/',
                        HTTP_HOST='localhost',
                        HTTP_ACCEPT='text/plain',
                    )
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json()['error']['code'], 'archive_unavailable')

    def test_fits_header_returns_not_found_when_sidecar_is_missing(self):
        with TemporaryDirectory() as archive_root:
            self.create_archive_record_path(archive_root)
            with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                response = assert_matches_contract(
                    self,
                    f'/api/v1/observations/{self.observation.pk}/fits-header/',
                    '/observations/{id}/fits-header/',
                    404,
                )

        self.assertEqual(response.json()['error']['code'], 'not_found')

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
                assert_matches_contract(self, url, template, status)

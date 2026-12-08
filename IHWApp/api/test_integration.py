"""End-to-end API integration tests.

One coherent mock archive is built through the ORM: a file-backed observation
for every discipline-specific metadata table (doctype), each with a fully
populated metadata row generated from the model's own field definitions. The
tests then walk every route and documented query parameter in the bundled
OpenAPI contract.
"""
import csv
import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.apps import apps
from django.core.cache import cache
from django.db import connection, models
from django.test import TransactionTestCase, override_settings

from core.models import (
    ApxIhwObscodes,
    IdxMetaAmdr,
    IdxMetaAmpg,
    IdxMetaAmsp,
    IdxMetaAmvis,
    IdxMetaAstrom,
    IdxMetaCommon,
    IdxMetaIrim,
    IdxMetaIrph,
    IdxMetaIrpol,
    IdxMetaIrsp,
    IdxMetaLspn,
    IdxMetaMsnrdr,
    IdxMetaMsnvis,
    IdxMetaNnsn,
    IdxMetaPflx,
    IdxMetaPmag,
    IdxMetaPpol,
    IdxMetaPsto,
    IdxMetaRscn,
    IdxMetaRsoc,
    IdxMetaRsoh,
    IdxMetaRsrdr,
    IdxMetaRssl,
    IdxMetaRsuv,
    IdxMetaSpectra,
    IhwEphemeris,
    IhwFileFilepath,
    IhwFilepath,
    IhwFiles,
    IhwNetwork,
    IhwSubnet,
    get_subnet_metadata_model,
)

from .contract_testing import SPEC_PATH, assert_matches_contract

# Canonical subnet code -> metadata model, one entry per doctype.
DOCTYPES = (
    ('AMDR', IdxMetaAmdr),
    ('AMPG', IdxMetaAmpg),
    ('AMSP', IdxMetaAmsp),
    ('AMV', IdxMetaAmvis),
    ('ASTR', IdxMetaAstrom),
    ('IRIM', IdxMetaIrim),
    ('IRPH', IdxMetaIrph),
    ('IRPOL', IdxMetaIrpol),
    ('IRSP', IdxMetaIrsp),
    ('LSPN', IdxMetaLspn),
    ('MSNRDR', IdxMetaMsnrdr),
    ('MSNVIS', IdxMetaMsnvis),
    ('NNSN', IdxMetaNnsn),
    ('PFLX', IdxMetaPflx),
    ('PMAG', IdxMetaPmag),
    ('PPOL', IdxMetaPpol),
    ('PSTO', IdxMetaPsto),
    ('RSCN', IdxMetaRscn),
    ('RSOC', IdxMetaRsoc),
    ('RSOH', IdxMetaRsoh),
    ('RSRDR', IdxMetaRsrdr),
    ('RSSL', IdxMetaRssl),
    ('RSUV', IdxMetaRsuv),
    ('SSSN', IdxMetaSpectra),
)
FIRST_OBSERVATION_DATE = date(1985, 12, 1)
SIDECAR_CODE = 'ASTR'
FITS_CARDS = [
    'SIMPLE  =                    T'.ljust(80),
    'BITPIX  =                   16'.ljust(80),
    'END'.ljust(80),
]
PDS_LABEL = 'PDS_VERSION_ID = PDS3\nTARGET_NAME = HALLEY\nEND\n'


def mock_value(field, index):
    """A distinct, valid value for a model field, chosen from its type."""
    if isinstance(field, models.DecimalField):
        whole = field.max_digits - field.decimal_places
        if field.decimal_places and whole:
            return Decimal(f'{index % 9 + 1}.5')
        if field.decimal_places:
            return Decimal('0.5')
        return Decimal(index % 9 + 1)
    if isinstance(field, models.FloatField):
        return index + 0.5
    if isinstance(field, models.BooleanField):
        return True
    if isinstance(field, models.IntegerField):
        return index % 100 + 1
    if isinstance(field, models.DateTimeField):
        return datetime(1985, 12, 1, 3, 15, tzinfo=timezone.utc)
    if isinstance(field, models.DateField):
        return FIRST_OBSERVATION_DATE
    if isinstance(field, models.TimeField):
        return time(3, 15)
    if isinstance(field, models.CharField):
        return f'{field.column}-{index}'[:field.max_length]
    if isinstance(field, models.TextField):
        return f'{field.column} text'
    raise AssertionError(f'No mock value for {field.__class__.__name__} {field.column}')


def metadata_fields(model):
    """Concrete data fields the API reports for a metadata model."""
    return [
        field for field in model._meta.concrete_fields
        if field.column not in {'id', 'meta_common_id'}
    ]


def normalise(value):
    """Reduce a model value to what the JSON API is expected to report."""
    if isinstance(value, (Decimal, float, int)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


class MockArchiveTestCase(TransactionTestCase):
    models = tuple(apps.get_app_config('core').get_models())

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
        for model in (
            *(model for _, model in DOCTYPES), IdxMetaCommon, IhwEphemeris,
            IhwFileFilepath, IhwFiles, IhwFilepath, IhwSubnet, IhwNetwork, ApxIhwObscodes,
        ):
            model.objects.all().delete()
        self.spec = json.loads(SPEC_PATH.read_text())
        self.network = IhwNetwork.objects.create(id=1, netnum=1, discipline='AMAT', name='Amateur')
        self.directory = IhwFilepath.objects.create(dirpath='data')
        self.observations = {}
        self.metadata = {}
        for index, (code, model) in enumerate(DOCTYPES):
            subnet = IhwSubnet.objects.create(subnet=code, subnet_name=code, discipline=self.network)
            archive_file = IhwFiles.objects.create(
                filename=f'{code}.fit', subnet=subnet, type='DATA',
                arch_ver='1', digest=f'{index:032d}', filesize=4,
            )
            IhwFileFilepath.objects.create(fileid=archive_file, filepathid=self.directory)
            observation = IdxMetaCommon.objects.create(
                network=self.network,
                date_obs=datetime(1985, 12, 1, 3, 15, tzinfo=timezone.utc) + timedelta(days=index),
                net_num=index + 1, syscode='SYS01', observer=f'Observer {index}',
                note_flag=0, object='Halley', idxfileid=archive_file, linenum=index + 1,
            )
            values = {
                field.name: mock_value(field, index + 1)
                for field in model._meta.concrete_fields
                if field.column not in {'id', 'meta_common_id'}
            }
            self.metadata[code] = model.objects.create(meta_common=observation, **values)
            self.observations[code] = observation
        self.sidecar_file = self.observations[SIDECAR_CODE].idxfileid
        self.sidecar_date = self.observations[SIDECAR_CODE].date_obs.date()
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.sidecar_file, date=self.sidecar_date,
            r=Decimal('1.25'),
        )
        self.observatory = ApxIhwObscodes.objects.create(
            system='SYS01', observatory='Observatory One', location='Hawaii',
        )

    def url(self, path):
        return f'/api/v1{path}'

    def check_contract(self, path, template, status):
        """Validate one response; the throttle counter is reset first so that
        sweeping many requests does not trip the 100/hour anonymous limit."""
        cache.clear()
        return assert_matches_contract(self, self.url(path), template, status)

    def archive_root(self):
        """A temporary archive holding the sidecar observation's files."""
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        record_directory = Path(root.name) / 'data'
        record_directory.mkdir()
        (record_directory / f'{SIDECAR_CODE}.fit').write_bytes(
            ''.join(FITS_CARDS).ljust(2880).encode('ascii')
        )
        (record_directory / f'{SIDECAR_CODE}.lbl').write_text(PDS_LABEL, encoding='ascii')
        return override_settings(IHW_ARCHIVE_ROOT=root.name)




class APIIntegrationTests(MockArchiveTestCase):
    # -- doctypes ----------------------------------------------------------
    def test_doctype_table_covers_every_discipline_metadata_model(self):
        discipline_tables = {
            model for model in self.models
            if model._meta.db_table.startswith('idx_meta_') and model is not IdxMetaCommon
        }
        self.assertEqual(discipline_tables, {model for _, model in DOCTYPES})

    def test_every_doctype_metadata_round_trips_all_fields(self):
        for code, model in DOCTYPES:
            with self.subTest(doctype=code):
                observation = self.observations[code]
                response = self.client.get(
                    self.url(f'/observations/{observation.pk}/metadata/'), HTTP_HOST='localhost',
                )
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(body['observation_id'], observation.pk)
                self.assertEqual(body['table'], model._meta.db_table)
                expected = {field.column for field in metadata_fields(model)}
                self.assertEqual(set(body['fields']), expected)
                stored = self.metadata[code]
                for field in metadata_fields(model):
                    actual = body['fields'][field.column]
                    wanted = normalise(getattr(stored, field.attname))
                    if isinstance(wanted, float):
                        self.assertAlmostEqual(float(actual), wanted, msg=field.column)
                    else:
                        self.assertEqual(actual, wanted, field.column)

    def test_missing_discipline_record_is_not_found_for_every_doctype(self):
        for code, model in DOCTYPES:
            with self.subTest(doctype=code):
                model.objects.filter(meta_common=self.observations[code]).delete()
                response = self.client.get(
                    self.url(f'/observations/{self.observations[code].pk}/metadata/'),
                    HTTP_HOST='localhost',
                )
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()['error']['code'], 'not_found')
                detail = self.client.get(
                    self.url(f'/observations/{self.observations[code].pk}/'), HTTP_HOST='localhost',
                )
                self.assertEqual(detail.status_code, 200)

    def test_subnet_aliases_resolve_to_their_doctype(self):
        for alias, model in (
            ('AMVIS', IdxMetaAmvis), ('ASTROM', IdxMetaAstrom),
            ('SPECTRA', IdxMetaSpectra), ('amdr', IdxMetaAmdr),
        ):
            with self.subTest(alias=alias):
                self.assertIs(get_subnet_metadata_model(alias), model)
        self.assertIsNone(get_subnet_metadata_model('NOPE'))

    # -- routes ------------------------------------------------------------

    def test_every_documented_route_matches_its_contract(self):
        first = self.observations[SIDECAR_CODE].pk
        routes = {
            '/identity/': '/identity/',
            '/help/': '/help/',
            '/files/': '/files/',
            f'/files/{self.sidecar_file.pk}/': '/files/{id}/',
            '/networks/': '/networks/',
            '/subnets/': '/subnets/',
            '/observatories/': '/observatories/',
            f'/observatories/{self.observatory.pk}/': '/observatories/{id}/',
            '/observers/': '/observers/',
            '/ephemeris/': '/ephemeris/',
            f'/ephemeris/{self.sidecar_date.isoformat()}/': '/ephemeris/{date}/',
            '/stats/summary/': '/stats/summary/',
            '/stats/by-network/': '/stats/by-network/',
            '/stats/by-date/': '/stats/by-date/',
            '/observations/': '/observations/',
            f'/observations/{first}/': '/observations/{id}/',
            f'/observations/{first}/metadata/': '/observations/{id}/metadata/',
            f'/observations/{first}/ephemeris/': '/observations/{id}/ephemeris/',
            f'/observations/{first}/file/': '/observations/{id}/file/',
            f'/observations/{first}/fits-header/': '/observations/{id}/fits-header/',
            f'/observations/{first}/pds-label/': '/observations/{id}/pds-label/',
        }
        covered = set()
        with self.archive_root():
            for path, template in routes.items():
                with self.subTest(route=template):
                    self.check_contract(path, template, 200)
                    covered.add(template)
            download = self.client.get(self.url(f'/files/{self.sidecar_file.pk}/download/'))
            self.assertEqual(download.status_code, 200)
            self.assertIn('attachment;', download['Content-Disposition'])
            covered.add('/files/{id}/download/')
        evaluate = self.client.post(
            self.url('/evaluate/'), {'rule': 'GetNetworks', 'parameters': {}},
            content_type='application/json',
        )
        self.assertEqual(evaluate.status_code, 200)
        covered.add('/evaluate/')

        self.assertEqual(set(self.spec['paths']), covered)

    def test_every_documented_not_found_matches_its_contract(self):
        missing = 999999
        routes = {
            '/files/{id}/': f'/files/{missing}/',
            '/files/{id}/download/': f'/files/{missing}/download/',
            '/observations/{id}/': f'/observations/{missing}/',
            '/observations/{id}/metadata/': f'/observations/{missing}/metadata/',
            '/observations/{id}/ephemeris/': f'/observations/{missing}/ephemeris/',
            '/observations/{id}/file/': f'/observations/{missing}/file/',
            '/observations/{id}/fits-header/': f'/observations/{missing}/fits-header/',
            '/observations/{id}/pds-label/': f'/observations/{missing}/pds-label/',
            '/observatories/{id}/': f'/observatories/{missing}/',
            '/ephemeris/{date}/': '/ephemeris/1900-01-01/',
        }
        with self.archive_root():
            for template, path in routes.items():
                with self.subTest(route=template):
                    self.check_contract(path, template, 404)

    def test_unavailable_archive_matches_the_503_contract(self):
        first = self.observations[SIDECAR_CODE].pk
        with TemporaryDirectory() as root:
            with override_settings(IHW_ARCHIVE_ROOT=str(Path(root) / 'unmounted')):
                for template, path in (
                    ('/observations/{id}/fits-header/', f'/observations/{first}/fits-header/'),
                    ('/observations/{id}/pds-label/', f'/observations/{first}/pds-label/'),
                    ('/files/{id}/download/', f'/files/{self.sidecar_file.pk}/download/'),
                ):
                    with self.subTest(route=template):
                        self.check_contract(path, template, 503)

    # -- parameters --------------------------------------------------------

    def sample_value(self, name, schema):
        overrides = {
            'fields': 'id', 'expand': 'metadata', 'network': 'AMAT', 'subnet': 'ASTR',
            'start_date': '1985-12-01', 'end_date': '1986-01-31', 'file_type': 'DATA',
        }
        if name in overrides:
            return overrides[name]
        if 'enum' in schema:
            return schema['enum'][0]
        return {'integer': '1', 'number': '1.5'}.get(schema.get('type'), 'x')

    def test_every_documented_query_parameter_is_accepted(self):
        for template, operations in self.spec['paths'].items():
            operation = operations.get('get')
            if not operation or '{' in template:
                continue
            for parameter in operation.get('parameters', []):
                if '$ref' in parameter:
                    parameter = self.spec['components']['parameters'][parameter['$ref'].split('/')[-1]]
                name = parameter['name']
                value = self.sample_value(name, parameter.get('schema', {}))
                if name == 'fields':
                    # Field names differ per resource; use one the resource really has.
                    cache.clear()
                    results = self.client.get(self.url(template), HTTP_HOST='localhost').json()['results']
                    value = next(iter(results[0]))
                with self.subTest(route=template, parameter=name):
                    self.check_contract(f'{template}?{name}={value}', template, 200)

    def test_malformed_parameters_match_the_400_contract(self):
        for template, query in (
            ('/files/', 'limit=0'),
            ('/networks/', 'limit=abc'),
            ('/subnets/', 'offset=-1'),
            ('/observatories/', 'fields=nope'),
            ('/observers/', 'limit=0'),
            ('/ephemeris/', 'start_date=not-a-date'),
            ('/stats/by-date/', 'interval=fortnight'),
            ('/observations/', 'start_date=12/07/1985'),
            ('/observations/', 'min_ra=abc'),
            ('/observations/', 'expand=unknown'),
            ('/observations/', 'ordering=nonsense'),
        ):
            with self.subTest(route=template, query=query):
                self.check_contract(f'{template}?{query}', template, 400)

    # -- features ----------------------------------------------------------

    def test_observation_walk_reaches_every_doctype_through_list_links(self):
        response = self.client.get(self.url('/observations/?limit=100'), HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 200)
        results = response.json()['results']
        self.assertEqual(response.json()['count'], len(DOCTYPES))
        self.assertEqual({item['id'] for item in results}, {o.pk for o in self.observations.values()})
        for item in results:
            with self.subTest(observation=item['id']):
                for suffix in ('', 'metadata/', 'file/'):
                    got = self.client.get(
                        self.url(f"/observations/{item['id']}/{suffix}"), HTTP_HOST='localhost',
                    )
                    self.assertEqual(got.status_code, 200, suffix)

    def test_pagination_visits_each_observation_once(self):
        seen = []
        for offset in range(0, len(DOCTYPES), 10):
            response = self.client.get(
                self.url(f'/observations/?limit=10&offset={offset}&ordering=date_obs'),
                HTTP_HOST='localhost',
            )
            self.assertEqual(response.status_code, 200)
            seen.extend(item['id'] for item in response.json()['results'])
        self.assertEqual(len(seen), len(DOCTYPES))
        self.assertEqual(len(set(seen)), len(DOCTYPES))

    def test_observation_csv_has_a_row_per_observation(self):
        response = self.client.get(
            self.url('/observations/'), HTTP_HOST='localhost', HTTP_ACCEPT='text/csv',
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('text/csv'))
        rows = list(csv.reader(StringIO(b''.join(response.streaming_content).decode('utf-8'))))
        self.assertEqual(len(rows) - 1, len(DOCTYPES))

    def test_evaluate_runs_every_rule_like_its_get_endpoint(self):
        rules = {
            'GetObservations': '/observations/', 'GetNetworks': '/networks/',
            'GetSubnets': '/subnets/', 'GetObservatories': '/observatories/',
            'GetObservers': '/observers/', 'GetEphemeris': '/ephemeris/', 'GetFiles': '/files/',
        }
        for rule, path in rules.items():
            with self.subTest(rule=rule):
                post = self.client.post(
                    self.url('/evaluate/'), {'rule': rule, 'parameters': {}},
                    content_type='application/json',
                )
                self.assertEqual(post.status_code, 200)
                get = self.client.get(self.url(path), HTTP_HOST='localhost')
                self.assertEqual(post.json()['items'], get.json()['results'])
        unknown = self.client.post(
            self.url('/evaluate/'), {'rule': 'Nope', 'parameters': {}},
            content_type='application/json',
        )
        self.assertEqual(unknown.status_code, 400)

    def test_statistics_agree_with_the_observation_list(self):
        total = len(DOCTYPES)
        listed = self.client.get(self.url('/observations/?limit=100'), HTTP_HOST='localhost')
        self.assertEqual(listed.json()['count'], total)

        cache.clear()
        summary = self.client.get(self.url('/stats/summary/'), HTTP_HOST='localhost').json()
        self.assertEqual(summary['total_observations'], total)
        self.assertEqual(summary['total_files'], total)
        self.assertEqual(summary['subnets'], total)
        self.assertEqual(summary['observations_by_network'], {'AMAT': total})

        cache.clear()
        by_network = self.client.get(self.url('/stats/by-network/'), HTTP_HOST='localhost').json()
        self.assertEqual([n['observation_count'] for n in by_network['networks']], [total])

        cache.clear()
        by_date = self.client.get(self.url('/stats/by-date/'), HTTP_HOST='localhost').json()
        self.assertEqual(sum(row['observation_count'] for row in by_date['data']), total)


class APIValidationAndFailureTests(MockArchiveTestCase):
    """Invalid-range, odd-input and read-failure paths, on the same mock archive."""

    def get(self, path, **headers):
        cache.clear()
        return self.client.get(self.url(path), HTTP_HOST='localhost', **headers)

    def test_non_finite_numbers_are_rejected(self):
        for query in (
            'lspn_min_exposure=nan', 'nnsn_max_exposure=inf', 'irsp_min_wavelength=nan',
            'pmag_max_magnitude=inf', 'rscn_min_frequency=nan', 'min_solar_distance=nan',
        ):
            with self.subTest(query=query):
                response = self.get(f'/observations/?{query}')
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['error']['status'], 400)

    def test_inverted_ranges_are_rejected(self):
        for query, field in (
            ('start_date=1986-01-01&end_date=1985-01-01', 'end_date'),
            ('min_solar_distance=3&max_solar_distance=1', 'max_solar_distance'),
            ('irsp_min_wavelength=5&irsp_max_wavelength=1', 'irsp_max_wavelength'),
        ):
            with self.subTest(query=query):
                response = self.get(f'/observations/?{query}')
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, json.dumps(response.json()))

    def test_subnet_filter_with_characters_the_database_cannot_store_matches_nothing(self):
        response = self.get('/observations/?subnet=%F0%9F%98%80')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)

    def test_duplicate_metadata_rows_are_reported_not_hidden(self):
        observation = self.observations['AMV']
        IdxMetaAmvis.objects.create(meta_common=observation, magnitude=Decimal('6.0'))
        cache.clear()
        with self.assertRaises(IdxMetaAmvis.MultipleObjectsReturned):
            self.client.get(self.url('/observations/?expand=metadata&limit=100'), HTTP_HOST='localhost')

    def test_unreadable_sidecars_are_reported_as_archive_unavailable(self):
        class Unreadable:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, *args):
                raise OSError('denied')

        pk = self.observations[SIDECAR_CODE].pk
        with self.archive_root():
            for path, name in (('fits-header', 'x.fit'), ('pds-label', 'x.lbl')):
                with self.subTest(path=path):
                    with patch('api.views.open_archive_sidecar', return_value=('available', Unreadable(), name)):
                        response = self.get(f'/observations/{pk}/{path}/')
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json()['error']['code'], 'archive_unavailable')

    def test_malformed_fits_header_is_reported_as_archive_unavailable(self):
        pk = self.observations[SIDECAR_CODE].pk
        with self.archive_root():
            with patch('api.views.read_fits_header_stream', side_effect=ValueError('bad')):
                response = self.get(f'/observations/{pk}/fits-header/')
        self.assertEqual(response.status_code, 503)

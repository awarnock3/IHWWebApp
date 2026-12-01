import csv
import errno
from datetime import date, datetime, timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection
from django.core.cache import cache
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext

from core.models import (
    IdxMetaAmdr,
    IdxMetaAmpg,
    IdxMetaAmsp,
    IdxMetaAmvis,
    IdxMetaAstrom,
    IdxMetaCommon,
    IdxMetaIrim,
    IdxMetaIrph,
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
        IdxMetaAmdr,
        IdxMetaAmpg,
        IdxMetaAmsp,
        IdxMetaAmvis,
        IdxMetaAstrom,
        IdxMetaIrim,
        IdxMetaIrph,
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
        IdxMetaAmdr.objects.all().delete()
        IdxMetaAmpg.objects.all().delete()
        IdxMetaAmsp.objects.all().delete()
        IdxMetaAmvis.objects.all().delete()
        IdxMetaAstrom.objects.all().delete()
        IdxMetaIrim.objects.all().delete()
        IdxMetaIrph.objects.all().delete()
        IdxMetaIrsp.objects.all().delete()
        IdxMetaLspn.objects.all().delete()
        IdxMetaMsnrdr.objects.all().delete()
        IdxMetaMsnvis.objects.all().delete()
        IdxMetaNnsn.objects.all().delete()
        IdxMetaPflx.objects.all().delete()
        IdxMetaPmag.objects.all().delete()
        IdxMetaPpol.objects.all().delete()
        IdxMetaPsto.objects.all().delete()
        IdxMetaRscn.objects.all().delete()
        IdxMetaRsoc.objects.all().delete()
        IdxMetaRsoh.objects.all().delete()
        IdxMetaRsrdr.objects.all().delete()
        IdxMetaRssl.objects.all().delete()
        IdxMetaRsuv.objects.all().delete()
        IdxMetaSpectra.objects.all().delete()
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

    def create_subnet_observation(self, code):
        subnet = IhwSubnet.objects.create(subnet=code, subnet_name=code, discipline=self.network)
        archive = IhwFiles.objects.create(
            filename=f'{code}.fit', subnet=subnet, type='FITS',
            arch_ver='1', digest=code, filesize=10,
        )
        return IdxMetaCommon.objects.create(
            network=self.network, date_obs=self.observation.date_obs, net_num=2,
            syscode='SYS', observer='Observer', note_flag=0,
            object='Halley', idxfileid=archive, linenum=1,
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

    def test_amateur_visual_filters_match_one_row_and_exclude_flagged_magnitudes(self):
        IdxMetaAmvis.objects.create(
            meta_common=self.observation, magnitude=7, tail_len=3, mag_gt='>',
        )
        IdxMetaAmvis.objects.create(
            meta_common=self.observation, magnitude=7, tail_len=20, mag_gt=None,
        )
        params = {
            'amvis_min_magnitude': '6', 'amvis_max_magnitude': '8',
            'amvis_min_tail_length': '2', 'amvis_max_tail_length': '4',
        }
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)

        visual = IdxMetaAmvis.objects.create(
            meta_common=self.observation, magnitude=7, tail_len=3, mag_gt=' ',
        )
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual([x['id'] for x in response.json()['results']], [self.observation.pk])
        post = self.client.post('/api/v1/evaluate/', {
            'rule': 'GetObservations', 'parameters': params,
        }, content_type='application/json')
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()['items'], response.json()['results'])
        csv_response = self.client.get('/api/v1/observations/', params, HTTP_ACCEPT='text/csv')
        rows = list(csv.DictReader(StringIO(b''.join(csv_response.streaming_content).decode())))
        self.assertEqual([int(row['id']) for row in rows], [self.observation.pk])
        visual.delete()
        response = self.client.get('/api/v1/observations/', {'amvis_max_tail_length': '4'})
        self.assertEqual(response.json()['count'], 1)

    def test_amateur_filters_require_matching_subnet_and_metadata(self):
        for code, model, field, value, parameter in (
            ('AMDR', IdxMetaAmdr, 'instrument', 'TE', 'amdr_instrument'),
            ('AMPG', IdxMetaAmpg, 'emulsion', 'Kodak', 'ampg_emulsion'),
            ('AMSP', IdxMetaAmsp, 'instrument', 'SP', 'amsp_instrument'),
        ):
            with self.subTest(subnet=code):
                subnet = IhwSubnet.objects.create(subnet=code, subnet_name=code, discipline=self.network)
                archive = IhwFiles.objects.create(
                    filename=f'{code}.fit', subnet=subnet, type='FITS',
                    arch_ver='1', digest=code, filesize=10,
                )
                obs = IdxMetaCommon.objects.create(
                    network=self.network, date_obs=self.observation.date_obs, net_num=2,
                    syscode='SYS', observer='Observer', note_flag=0,
                    object='Halley', idxfileid=archive, linenum=1,
                )
                model.objects.create(meta_common=obs, **{field: value})
                model.objects.create(meta_common=self.observation, **{field: value})
                params = {parameter: value.lower()}
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([x['id'] for x in response.json()['results']], [obs.pk])
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], response.json()['results'])
                self.assertEqual(self.client.get('/api/v1/observations/', {
                    parameter: value.lower(), 'subnet': 'AMV',
                }).json()['count'], 0)

        response = self.client.get('/api/v1/observations/', {
            'amdr_instrument': 'TE', 'ampg_emulsion': 'Kodak',
        })
        self.assertEqual(response.json()['count'], 0)

    def test_amateur_filter_validation(self):
        for params in (
            {'amvis_min_magnitude': '8', 'amvis_max_magnitude': '6'},
            {'amvis_min_tail_length': '5', 'amvis_max_tail_length': '4'},
            {'amvis_min_tail_length': '-1'},
            {'amvis_max_magnitude': 'nan'},
            {'amdr_instrument': '12345'},
            {'ampg_emulsion': 'x' * 15},
            {'amsp_instrument': '12345'},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get('/api/v1/observations/', params).status_code, 400)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 400)

    def test_amateur_visual_extreme_finite_bounds_do_not_error(self):
        IdxMetaAmvis.objects.create(meta_common=self.observation, magnitude=7, tail_len=3)
        for params, count in (
            ({'amvis_min_magnitude': '1e100'}, 0),
            ({'amvis_max_magnitude': '1e100'}, 1),
            ({'amvis_max_magnitude': '-1e100'}, 0),
            ({'amvis_max_tail_length': '1e100'}, 1),
        ):
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], count)

    def test_amateur_visual_alias_missing_metadata_and_pagination(self):
        self.subnet.subnet = 'AMVIS'
        self.subnet.save()
        IdxMetaAmvis.objects.create(meta_common=self.observation, magnitude=7, tail_len=3)
        for number in range(5):
            obs = IdxMetaCommon.objects.create(
                network=self.network, date_obs=self.observation.date_obs, net_num=20 + number,
                syscode='SYS', observer='Observer', note_flag=0,
                object='Halley', idxfileid=self.archive_file, linenum=20 + number,
            )
            if number < 4:
                IdxMetaAmvis.objects.create(meta_common=obs, magnitude=7, tail_len=3)
        params = {'amvis_min_tail_length': '3', 'limit': '1'}
        with CaptureQueriesContext(connection) as one:
            response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(response.json()['count'], 5)
        self.assertEqual(len(response.json()['results']), 1)
        self.assertIsNotNone(response.json()['next'])
        params['limit'] = '10'
        with CaptureQueriesContext(connection) as page:
            response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(len(response.json()['results']), 5)
        self.assertLessEqual(len(page), len(one))

    def test_amateur_visual_bounds_preserve_precision(self):
        IdxMetaAmvis.objects.create(meta_common=self.observation, magnitude=7, tail_len=3)
        for params in (
            {'amvis_min_magnitude': '7.00001'},
            {'amvis_max_magnitude': '6.99999'},
            {'amvis_min_tail_length': '3.000001'},
            {'amvis_max_tail_length': '2.999999'},
        ):
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], 0)

    def test_infrared_filters_match_only_correct_subnet_and_get_post(self):
        for code, model, field, value, parameter in (
            ('IRIM', IdxMetaIrim, 'filter', 'K', 'irim_filter'),
            ('IRPH', IdxMetaIrph, 'irphot_type', 'flux', 'irph_type'),
        ):
            with self.subTest(subnet=code):
                obs = self.create_subnet_observation(code)
                model.objects.create(meta_common=obs, syscode='IR', **{field: value})
                model.objects.create(meta_common=self.observation, syscode='IR', **{field: value})
                params = {parameter: value.swapcase()}
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual(get.status_code, 200)
                self.assertEqual([x['id'] for x in get.json()['results']], [obs.pk])
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], get.json()['results'])
                self.assertEqual(self.client.get('/api/v1/observations/', {
                    parameter: 'notmatch',
                }).json()['count'], 0)

    def test_spectral_overlap_and_resolution_match_one_complete_row(self):
        for code, model, prefix, lo, hi, lower, upper in (
            ('IRSP', IdxMetaIrsp, 'irsp', 'spectral_range_lo', 'spectral_range_hi', 3, 5),
            ('SSSN', IdxMetaSpectra, 'spectra', 'range_lo', 'range_hi', 3000, 5000),
        ):
            with self.subTest(subnet=code):
                obs = self.create_subnet_observation(code)
                base = {'meta_common': obs}
                if code == 'IRSP':
                    base['syscode'] = 'IR'
                model.objects.create(**base, **{lo: lower, hi: upper, 'resolution': 10})
                model.objects.create(**base, **{lo: upper + 1, hi: upper + 2, 'resolution': 1})
                model.objects.create(**base, **{lo: None, hi: upper, 'resolution': 1})
                model.objects.create(**base, **{lo: lower, hi: None, 'resolution': 1})
                model.objects.create(**base, **{lo: upper, hi: lower, 'resolution': 1})
                params = {
                    f'{prefix}_min_wavelength': str(upper),
                    f'{prefix}_max_wavelength': str(upper),
                    f'{prefix}_max_resolution': '2',
                }
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], 0)
                model.objects.create(**base, **{lo: lower, hi: upper, 'resolution': 1})
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual([x['id'] for x in response.json()['results']], [obs.pk])
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], response.json()['results'])
                csv_response = self.client.get('/api/v1/observations/', params, HTTP_ACCEPT='text/csv')
                rows = list(csv.DictReader(StringIO(b''.join(csv_response.streaming_content).decode())))
                self.assertEqual([int(row['id']) for row in rows], [obs.pk])
                one_sided = {f'{prefix}_min_wavelength': str(upper + 3)}
                self.assertEqual(self.client.get('/api/v1/observations/', one_sided).json()['count'], 0)

    def test_spectroscopy_quality_and_resolution_precision(self):
        obs = self.create_subnet_observation('SPECTRA')
        IdxMetaSpectra.objects.create(
            meta_common=obs, range_lo=4000, range_hi=5000, resolution=1, quality='Good',
        )
        params = {'spectra_quality': 'good', 'spectra_min_resolution': '1'}
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual([x['id'] for x in response.json()['results']], [obs.pk])
        params['spectra_min_resolution'] = '1.000000001'
        self.assertEqual(self.client.get('/api/v1/observations/', params).json()['count'], 0)

    def test_spectroscopy_fractional_wavelength_and_large_bounds(self):
        obs = self.create_subnet_observation('SSSN')
        IdxMetaSpectra.objects.create(meta_common=obs, range_lo=4000, range_hi=5000)
        for params, count in (
            ({'spectra_min_wavelength': '5000'}, 1),
            ({'spectra_min_wavelength': '5000.001'}, 0),
            ({'spectra_max_wavelength': '3999.999'}, 0),
            ({'spectra_max_wavelength': '1e100'}, 1),
            ({'spectra_min_wavelength': '1e100'}, 0),
        ):
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], count)

    def test_spectral_filter_validation_get_and_post(self):
        for params in (
            {'irsp_min_wavelength': '5', 'irsp_max_wavelength': '4'},
            {'spectra_min_wavelength': '5000', 'spectra_max_wavelength': '4000'},
            {'irsp_min_resolution': '2', 'irsp_max_resolution': '1'},
            {'spectra_min_resolution': '2', 'spectra_max_resolution': '1'},
            {'irsp_min_wavelength': '-1'},
            {'spectra_max_resolution': 'nan'},
            {'irim_filter': 'x' * 11},
            {'irph_type': 'x' * 13},
            {'spectra_quality': 'x' * 11},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get('/api/v1/observations/', params).status_code, 400)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 400)

    def test_photometry_filters_are_subnet_scoped_and_get_post_match(self):
        for code, model, parameter in (
            ('PFLX', IdxMetaPflx, 'pflx_filter'),
            ('PMAG', IdxMetaPmag, 'pmag_filter'),
            ('PPOL', IdxMetaPpol, 'ppol_filter'),
            ('PSTO', IdxMetaPsto, 'psto_filter'),
        ):
            with self.subTest(code=code):
                obs = self.create_subnet_observation(code)
                model.objects.create(meta_common=obs, filter_name='V')
                model.objects.create(meta_common=self.observation, filter_name='V')
                params = {parameter: 'v'}
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual(get.status_code, 200)
                self.assertEqual([item['id'] for item in get.json()['results']], [obs.pk])
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], get.json()['results'])
        ppol = IdxMetaPpol.objects.get(filter_name='V', meta_common__idxfileid__subnet__subnet='PPOL')
        for number in range(3):
            extra = IdxMetaCommon.objects.create(
                network=self.network, date_obs=self.observation.date_obs, net_num=20 + number,
                syscode='SYS', observer='Observer', note_flag=0,
                object='Halley', idxfileid=ppol.meta_common.idxfileid, linenum=20 + number,
            )
            if number < 2:
                IdxMetaPpol.objects.create(meta_common=extra, filter_name='V')
        params = {'ppol_filter': 'v', 'limit': '1'}
        with CaptureQueriesContext(connection) as one:
            response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(response.json()['count'], 3)
        params['limit'] = '10'
        with CaptureQueriesContext(connection) as page:
            response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(len(response.json()['results']), 3)
        self.assertLessEqual(len(page), len(one))
        response = self.client.get('/api/v1/observations/', {
            'pmag_filter': 'V', 'ppol_filter': 'V',
        })
        self.assertEqual(response.json()['count'], 0)

    def test_photometry_bounds_match_one_row_and_exclude_flagged_limits(self):
        for code, model, prefix, field, flag, value in (
            ('PFLX', IdxMetaPflx, 'pflx', 'log_flux', 'limit_flag', -12),
            ('PMAG', IdxMetaPmag, 'pmag', 'magnitude', 'mag_lt', 7),
        ):
            with self.subTest(code=code):
                obs = self.create_subnet_observation(code)
                model.objects.create(meta_common=obs, filter_name='V', **{field: value, flag: '<'})
                model.objects.create(meta_common=obs, filter_name='B', **{field: value})
                params = {
                    f'{prefix}_filter': 'v',
                    f'{prefix}_min_{"log_flux" if prefix == "pflx" else "magnitude"}': str(value),
                    f'{prefix}_max_{"log_flux" if prefix == "pflx" else "magnitude"}': str(value),
                }
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], 0)
                self.assertEqual(self.client.get('/api/v1/observations/', {
                    f'{prefix}_filter': 'v',
                }).json()['count'], 1)
                measurement = model.objects.create(meta_common=obs, filter_name='V', **{field: value, flag: ' '})
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual([item['id'] for item in get.json()['results']], [obs.pk])
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], get.json()['results'])
                csv_response = self.client.get('/api/v1/observations/', params, HTTP_ACCEPT='text/csv')
                rows = list(csv.DictReader(StringIO(b''.join(csv_response.streaming_content).decode())))
                self.assertEqual([int(row['id']) for row in rows], [obs.pk])
                setattr(measurement, flag, None)
                measurement.save(update_fields=[flag])
                self.assertEqual(self.client.get('/api/v1/observations/', params).json()['count'], 1)
                measurement.delete()
                for bound in ('min', 'max'):
                    response = self.client.get('/api/v1/observations/', {
                        f'{prefix}_filter': 'v', f'{prefix}_{bound}_{field}': str(value),
                    })
                    self.assertEqual(response.json()['count'], 0)

    def test_polarization_bounds_are_inclusive_signed_and_same_row(self):
        obs = self.create_subnet_observation('PPOL')
        IdxMetaPpol.objects.create(meta_common=obs, filter_name='V', polarization=-2)
        IdxMetaPpol.objects.create(meta_common=obs, filter_name='B', polarization=1)
        params = {'ppol_filter': 'v', 'ppol_min_polarization': '1', 'ppol_max_polarization': '1'}
        response = self.client.get('/api/v1/observations/', params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)
        params.update(ppol_min_polarization='-2', ppol_max_polarization='-2')
        get = self.client.get('/api/v1/observations/', params)
        self.assertEqual([item['id'] for item in get.json()['results']], [obs.pk])
        post = self.client.post('/api/v1/evaluate/', {
            'rule': 'GetObservations', 'parameters': params,
        }, content_type='application/json')
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()['items'], get.json()['results'])

    def test_photometry_filter_validation_get_and_post(self):
        for params in (
            {'pflx_min_log_flux': '2', 'pflx_max_log_flux': '1'},
            {'pmag_min_magnitude': '8', 'pmag_max_magnitude': '7'},
            {'ppol_min_polarization': '3', 'ppol_max_polarization': '2'},
            {'pflx_min_log_flux': 'nan'},
            {'ppol_max_polarization': 'inf'},
            {'pflx_filter': 'x' * 11},
            {'pmag_filter': 'x' * 5},
            {'ppol_filter': 'x' * 5},
            {'psto_filter': 'x' * 5},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get('/api/v1/observations/', params).status_code, 400)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 400)

    def test_imaging_filters_match_same_row_subnet_and_get_post(self):
        for code, model, prefix in (
            ('LSPN', IdxMetaLspn, 'lspn'),
            ('NNSN', IdxMetaNnsn, 'nnsn'),
        ):
            with self.subTest(subnet=code):
                obs = self.create_subnet_observation(code)
                base = {'filter_name': 'Red', 'exposure': 120, 'data_quality': 'Good'}
                if code == 'LSPN':
                    base['detector'] = 'CCD'
                model.objects.create(meta_common=self.observation, **base)
                model.objects.create(meta_common=obs, **{**base, 'exposure': 200})
                model.objects.create(meta_common=obs, **{**base, 'filter_name': 'Blue'})
                params = {
                    f'{prefix}_filter': 'red', f'{prefix}_min_exposure': '120',
                    f'{prefix}_max_exposure': '120', f'{prefix}_data_quality': 'good',
                }
                if code == 'LSPN':
                    params['lspn_detector'] = 'ccd'
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual(get.status_code, 200)
                self.assertEqual(get.json()['count'], 0)
                model.objects.create(meta_common=obs, **base)
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual([item['id'] for item in get.json()['results']], [obs.pk])
                for name, value in ((f'{prefix}_filter', 'other'), (f'{prefix}_data_quality', 'bad')):
                    self.assertEqual(self.client.get('/api/v1/observations/', {
                        **params, name: value,
                    }).json()['count'], 0)
                if code == 'LSPN':
                    self.assertEqual(self.client.get('/api/v1/observations/', {
                        **params, 'lspn_detector': 'other',
                    }).json()['count'], 0)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], get.json()['results'])
                csv_response = self.client.get('/api/v1/observations/', params, HTTP_ACCEPT='text/csv')
                rows = list(csv.DictReader(StringIO(b''.join(csv_response.streaming_content).decode())))
                self.assertEqual([int(row['id']) for row in rows], [obs.pk])
                self.assertEqual(self.client.get('/api/v1/observations/', {
                    f'{prefix}_min_exposure': '120.001',
                    f'{prefix}_max_exposure': '199.999',
                }).json()['count'], 0)
                for number in range(3):
                    extra = IdxMetaCommon.objects.create(
                        network=self.network, date_obs=self.observation.date_obs, net_num=20 + number,
                        syscode='SYS', observer='Observer', note_flag=0, object='Halley',
                        idxfileid=obs.idxfileid, linenum=20 + number,
                    )
                    if number < 2:
                        model.objects.create(meta_common=extra, **base)
                with CaptureQueriesContext(connection) as one:
                    response = self.client.get('/api/v1/observations/', {**params, 'limit': '1'})
                self.assertEqual(response.json()['count'], 3)
                self.assertIsNotNone(response.json()['next'])
                with CaptureQueriesContext(connection) as page:
                    response = self.client.get('/api/v1/observations/', {**params, 'limit': '10'})
                self.assertEqual(len(response.json()['results']), 3)
                self.assertLessEqual(len(page), len(one))
        self.assertEqual(self.client.get('/api/v1/observations/', {
            'lspn_filter': 'red', 'nnsn_filter': 'red',
        }).json()['count'], 0)

    def test_imaging_filters_reject_invalid_bounds_and_strings_get_and_post(self):
        for params in (
            {'lspn_min_exposure': '-1'}, {'nnsn_max_exposure': '-1'},
            {'lspn_min_exposure': '2', 'lspn_max_exposure': '1'},
            {'nnsn_min_exposure': '2', 'nnsn_max_exposure': '1'},
            {'lspn_min_exposure': 'nan'}, {'nnsn_max_exposure': 'inf'},
            {'lspn_filter': 'x' * 26}, {'nnsn_filter': 'x' * 26},
            {'lspn_detector': 'x' * 33},
            {'lspn_data_quality': 'x' * 21}, {'nnsn_data_quality': 'x' * 11},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get('/api/v1/observations/', params).status_code, 400)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 400)

    def test_meteor_shower_filters_are_subnet_scoped_and_get_post_match(self):
        for code, model, prefix in (
            ('MSNRDR', IdxMetaMsnrdr, 'msnrdr'),
            ('MSNVIS', IdxMetaMsnvis, 'msnvis'),
        ):
            with self.subTest(subnet=code):
                obs = self.create_subnet_observation(code)
                model.objects.create(meta_common=self.observation, shower='ORIONID')
                model.objects.create(meta_common=obs, shower='Orionid')
                params = {f'{prefix}_shower': 'orionid'}
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual(get.status_code, 200)
                self.assertEqual([item['id'] for item in get.json()['results']], [obs.pk])
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], get.json()['results'])
                self.assertEqual(self.client.get('/api/v1/observations/', {
                    f'{prefix}_shower': 'orion',
                }).json()['count'], 0)
        self.assertEqual(self.client.get('/api/v1/observations/', {
            'msnrdr_shower': 'orionid', 'msnvis_shower': 'orionid',
        }).json()['count'], 0)

    def test_meteor_radar_count_bounds_require_one_row(self):
        obs = self.create_subnet_observation('MSNRDR')
        IdxMetaMsnrdr.objects.create(meta_common=obs, shower='Orionid', total_count=10)
        IdxMetaMsnrdr.objects.create(meta_common=obs, shower='Other', total_count=20)
        IdxMetaMsnrdr.objects.create(meta_common=obs, shower='Orionid', total_count=None)
        params = {'msnrdr_shower': 'orionid', 'msnrdr_min_total_count': '20', 'msnrdr_max_total_count': '20'}
        get = self.client.get('/api/v1/observations/', params)
        self.assertEqual(get.status_code, 200)
        self.assertEqual(get.json()['count'], 0)
        IdxMetaMsnrdr.objects.create(meta_common=obs, shower='Orionid', total_count=20)
        IdxMetaMsnrdr.objects.create(meta_common=obs, shower='Orionid', total_count=20)
        get = self.client.get('/api/v1/observations/', params)
        self.assertEqual([item['id'] for item in get.json()['results']], [obs.pk])
        post = self.client.post('/api/v1/evaluate/', {
            'rule': 'GetObservations', 'parameters': params,
        }, content_type='application/json')
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()['items'], get.json()['results'])
        csv_response = self.client.get('/api/v1/observations/', params, HTTP_ACCEPT='text/csv')
        rows = list(csv.DictReader(StringIO(b''.join(csv_response.streaming_content).decode())))
        self.assertEqual([int(row['id']) for row in rows], [obs.pk])
        null_obs = IdxMetaCommon.objects.create(
            network=self.network, date_obs=self.observation.date_obs, net_num=42,
            syscode='SYS', observer='Observer', note_flag=0, object='Halley',
            idxfileid=obs.idxfileid, linenum=42,
        )
        IdxMetaMsnrdr.objects.create(meta_common=null_obs, shower='Orionid', total_count=None)
        for params, count in (
            ({'msnrdr_min_total_count': '0', 'msnrdr_max_total_count': '9'}, 0),
            ({'msnrdr_min_total_count': '21'}, 0),
            ({'msnrdr_min_total_count': '1' + '0' * 100}, 0),
            ({'msnrdr_max_total_count': '1' + '0' * 100}, 1),
        ):
            with self.subTest(params=params):
                response = self.client.get('/api/v1/observations/', params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], count)
        for number in range(2):
            extra = IdxMetaCommon.objects.create(
                network=self.network, date_obs=self.observation.date_obs, net_num=20 + number,
                syscode='SYS', observer='Observer', note_flag=0, object='Halley',
                idxfileid=obs.idxfileid, linenum=20 + number,
            )
            IdxMetaMsnrdr.objects.create(meta_common=extra, shower='Orionid', total_count=20)
        params = {'msnrdr_shower': 'orionid', 'msnrdr_min_total_count': '20'}
        with CaptureQueriesContext(connection) as one:
            response = self.client.get('/api/v1/observations/', {**params, 'limit': '1'})
        self.assertEqual(response.json()['count'], 3)
        self.assertIsNotNone(response.json()['next'])
        with CaptureQueriesContext(connection) as page:
            response = self.client.get('/api/v1/observations/', {**params, 'limit': '10'})
        self.assertEqual(len(response.json()['results']), 3)
        self.assertLessEqual(len(page), len(one))

    def test_meteor_filter_validation_get_and_post(self):
        for params in (
            {'msnrdr_min_total_count': '-1'},
            {'msnrdr_max_total_count': '1.5'},
            {'msnrdr_min_total_count': '2', 'msnrdr_max_total_count': '1'},
            {'msnrdr_shower': 'x' * 21},
            {'msnvis_shower': 'x' * 21},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get('/api/v1/observations/', params).status_code, 400)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 400)

    def test_radio_filters_match_same_row_subnet_and_get_post(self):
        for code, model in (
            ('RSCN', IdxMetaRscn), ('RSOC', IdxMetaRsoc), ('RSOH', IdxMetaRsoh),
            ('RSRDR', IdxMetaRsrdr), ('RSSL', IdxMetaRssl), ('RSUV', IdxMetaRsuv),
        ):
            with self.subTest(subnet=code):
                prefix = code.lower()
                obs = self.create_subnet_observation(code)
                base = {'cent_freq': 100, 'bandwidth': 10, 'dat_type': 'LINE'}
                model.objects.create(meta_common=self.observation, **base)
                model.objects.create(meta_common=obs, **{**base, 'bandwidth': 20})
                model.objects.create(meta_common=obs, **{**base, 'cent_freq': 90})
                model.objects.create(meta_common=obs, **{**base, 'cent_freq': None})
                model.objects.create(meta_common=obs, **{**base, 'bandwidth': None})
                params = {
                    f'{prefix}_min_frequency': '100', f'{prefix}_max_frequency': '100',
                    f'{prefix}_min_bandwidth': '10', f'{prefix}_max_bandwidth': '10',
                    f'{prefix}_data_type': 'line',
                }
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual(get.status_code, 200)
                self.assertEqual(get.json()['count'], 0)
                model.objects.create(meta_common=obs, **base)
                get = self.client.get('/api/v1/observations/', params)
                self.assertEqual([item['id'] for item in get.json()['results']], [obs.pk])
                self.assertEqual(self.client.get('/api/v1/observations/', {
                    **params, f'{prefix}_data_type': 'other',
                }).json()['count'], 0)
                post = self.client.post('/api/v1/evaluate/', {
                    'rule': 'GetObservations', 'parameters': params,
                }, content_type='application/json')
                self.assertEqual(post.status_code, 200)
                self.assertEqual(post.json()['items'], get.json()['results'])
                csv_response = self.client.get('/api/v1/observations/', params, HTTP_ACCEPT='text/csv')
                rows = list(csv.DictReader(StringIO(b''.join(csv_response.streaming_content).decode())))
                self.assertEqual([int(row['id']) for row in rows], [obs.pk])
                for bad in (
                    {f'{prefix}_min_frequency': '101'},
                    {f'{prefix}_max_frequency': '89'},
                    {f'{prefix}_min_bandwidth': '21'},
                    {f'{prefix}_max_bandwidth': '9'},
                ):
                    self.assertEqual(self.client.get('/api/v1/observations/', bad).json()['count'], 0)
                if code == 'RSOH':
                    for number in range(2):
                        extra = IdxMetaCommon.objects.create(
                            network=self.network, date_obs=self.observation.date_obs, net_num=20 + number,
                            syscode='SYS', observer='Observer', note_flag=0, object='Halley',
                            idxfileid=obs.idxfileid, linenum=20 + number,
                        )
                        model.objects.create(meta_common=extra, **base)
                    with CaptureQueriesContext(connection) as one:
                        response = self.client.get('/api/v1/observations/', {**params, 'limit': '1'})
                    self.assertEqual(response.json()['count'], 3)
                    self.assertIsNotNone(response.json()['next'])
                    with CaptureQueriesContext(connection) as page:
                        response = self.client.get('/api/v1/observations/', {**params, 'limit': '10'})
                    self.assertEqual(len(response.json()['results']), 3)
                    self.assertLessEqual(len(page), len(one))
        self.assertEqual(self.client.get('/api/v1/observations/', {
            'rscn_data_type': 'line', 'rsoh_data_type': 'line',
        }).json()['count'], 0)

    def test_radio_filter_validation_get_and_post(self):
        for prefix in ('rscn', 'rsoc', 'rsoh', 'rsrdr', 'rssl', 'rsuv'):
            for params in (
                {f'{prefix}_min_frequency': '-1'},
                {f'{prefix}_max_bandwidth': '-1'},
                {f'{prefix}_min_frequency': '2', f'{prefix}_max_frequency': '1'},
                {f'{prefix}_min_bandwidth': '2', f'{prefix}_max_bandwidth': '1'},
                {f'{prefix}_min_frequency': 'nan'},
                {f'{prefix}_max_bandwidth': 'inf'},
                {f'{prefix}_data_type': 'x' * 11},
            ):
                with self.subTest(params=params):
                    self.assertEqual(self.client.get('/api/v1/observations/', params).status_code, 400)
                    post = self.client.post('/api/v1/evaluate/', {
                        'rule': 'GetObservations', 'parameters': params,
                    }, content_type='application/json')
                    self.assertEqual(post.status_code, 400)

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

    def test_csv_export_validation_errors_are_json(self):
        cases = (
            ({'limit': '0'}, 'limit'),
            ({'file_id': 'not-a-number'}, 'file_id'),
            ({'min_decl': '20', 'max_decl': '10'}, 'min_decl'),
        )
        for parameters, field in cases:
            with self.subTest(parameters=parameters):
                response = self.client.get(
                    '/api/v1/observations/', parameters, HTTP_ACCEPT='text/csv',
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response['Content-Type'], 'application/json')
                error = response.json()['error']
                self.assertEqual(error['code'], 'invalid_parameter')
                self.assertEqual(error['status'], 400)
                self.assertIn(field, error['message'])

    def test_csv_export_method_errors_are_json(self):
        response = self.client.post('/api/v1/observations/', HTTP_ACCEPT='text/csv')
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(response.json()['error']['status'], 405)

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

    def test_html_file_viewer_reads_valid_primary_path(self):
        with TemporaryDirectory() as root:
            path = self.create_archive_record_path(root).with_suffix('.fit')
            path.write_bytes(b'First line\r\nSecond line\xff')
            for archive_root in (root, f'{root}/'):
                with self.subTest(archive_root=archive_root):
                    with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                        response = self.client.get(f'/file/{self.archive_file.pk}/')
                    self.assertContains(response, 'First line')
                    self.assertEqual(response.context['file_content'], 'First line\nSecond line\ufffd')
                    self.assertEqual(response.context['total_lines'], 2)
                    self.assertContains(response, '$ARCHIVE_ROOT/records/observation.fit')
                    self.assertNotContains(response, root)

    def test_html_file_viewer_rejects_unsafe_catalog_paths(self):
        directory = IhwFilepath.objects.create(dirpath='placeholder')
        IhwFileFilepath.objects.create(fileid=self.archive_file, filepathid=directory)
        with TemporaryDirectory() as temp:
            root = Path(temp) / 'archive'
            outside = Path(temp) / 'outside'
            root.mkdir()
            outside.mkdir()
            (outside / 'observation.fit').write_text('OUTSIDE SECRET')
            (root / 'linked').symlink_to(outside, target_is_directory=True)
            final = root / 'final'
            final.mkdir()
            (final / 'observation.fit').symlink_to(outside / 'observation.fit')
            irregular = root / 'irregular'
            irregular.mkdir()
            (irregular / 'observation.fit').mkdir()
            with override_settings(IHW_ARCHIVE_ROOT=f'{root}/'):
                for path in ('../outside', str(outside), 'linked', 'final', 'irregular'):
                    with self.subTest(path=path):
                        directory.dirpath = path
                        directory.save(update_fields=['dirpath'])
                        response = self.client.get(f'/file/{self.archive_file.pk}/')
                        self.assertEqual(response.status_code, 404)
                        self.assertNotContains(response, 'OUTSIDE SECRET', status_code=404)

    def test_html_file_viewer_rejects_unsafe_filename(self):
        directory = IhwFilepath.objects.create(dirpath='records')
        IhwFileFilepath.objects.create(fileid=self.archive_file, filepathid=directory)
        with TemporaryDirectory() as temp:
            root = Path(temp) / 'archive'
            (root / 'records').mkdir(parents=True)
            (root / 'secret.txt').write_text('OUTSIDE SECRET')
            self.archive_file.filename = '../secret.txt'
            self.archive_file.save(update_fields=['filename'])
            with override_settings(IHW_ARCHIVE_ROOT=f'{root}/'):
                response = self.client.get(f'/file/{self.archive_file.pk}/')
            self.assertEqual(response.status_code, 404)
            self.assertNotContains(response, 'OUTSIDE SECRET', status_code=404)

    def test_sidecars_reject_paths_outside_archive_and_non_regular_files(self):
        directory = IhwFilepath.objects.create(dirpath='placeholder')
        IhwFileFilepath.objects.create(fileid=self.archive_file, filepathid=directory)
        fits_content = ''.join([
            'SIMPLE  =                    T'.ljust(80),
            "OBJECT  = 'OUTSIDE'".ljust(80),
            'END'.ljust(80),
        ]).ljust(2880).encode('ascii')
        with TemporaryDirectory() as temp:
            root = Path(temp) / 'archive'
            outside = Path(temp) / 'outside'
            root.mkdir()
            outside.mkdir()
            (outside / 'observation.fit').write_bytes(fits_content)
            (outside / 'observation.lbl').write_text('OUTSIDE', encoding='ascii')
            (root / 'linked').symlink_to(outside, target_is_directory=True)
            final = root / 'final'
            final.mkdir()
            for suffix in ('.fit', '.lbl'):
                (final / f'observation{suffix}').symlink_to(outside / f'observation{suffix}')
            irregular = root / 'irregular'
            irregular.mkdir()
            for suffix in ('.fit', '.lbl'):
                (irregular / f'observation{suffix}').mkdir()

            with override_settings(IHW_ARCHIVE_ROOT=f'{root}/'):
                for path in ('../outside', str(outside), 'linked', 'final', 'irregular'):
                    directory.dirpath = path
                    directory.save(update_fields=['dirpath'])
                    with self.subTest(path=path, check='flags'):
                        detail = self.client.get(f'/api/v1/observations/{self.observation.pk}/file/')
                        self.assertEqual(detail.status_code, 200)
                        self.assertIsNone(detail.json()['has_fits_header'])
                        self.assertIsNone(detail.json()['has_pds_label'])
                        expanded = self.client.get(
                            f'/api/v1/observations/{self.observation.pk}/', {'expand': 'file'},
                        ).json()['file']
                        self.assertIsNone(expanded['has_fits_header'])
                        self.assertIsNone(expanded['has_pds_label'])
                        html_detail = self.client.get(f'/search/observation/{self.observation.pk}/')
                        self.assertEqual(html_detail.status_code, 200)
                        self.assertFalse(html_detail.context['has_fits'])
                        self.assertFalse(html_detail.context['has_pds_label'])
                    for endpoint in ('fits-header', 'pds-label'):
                        with self.subTest(path=path, endpoint=endpoint, interface='api'):
                            api = self.client.get(f'/api/v1/observations/{self.observation.pk}/{endpoint}/')
                            self.assertEqual(api.status_code, 503)
                            self.assertEqual(api.json()['error']['code'], 'archive_unavailable')
                        with self.subTest(path=path, endpoint=endpoint, interface='html'):
                            html = self.client.get(f'/search/observation/{self.observation.pk}/{endpoint}/')
                            self.assertNotEqual(html.status_code, 200)
                            self.assertNotContains(html, 'OUTSIDE', status_code=html.status_code)

    def test_sidecar_extension_priority_and_html_content(self):
        cards = [
            'SIMPLE  =                    T'.ljust(80),
            "OBJECT  = 'HALLEY'".ljust(80),
            'END'.ljust(80),
        ]
        with TemporaryDirectory() as root:
            base = self.create_archive_record_path(root)
            for suffix in ('.fit', '.fits', '.hdr'):
                base.with_suffix(suffix).write_bytes(''.join(cards).ljust(2880).encode('ascii'))
            base.with_suffix('.lbl').write_text('TARGET_NAME = HALLEY\n', encoding='ascii')
            with override_settings(IHW_ARCHIVE_ROOT=root):
                html_fits = self.client.get(f'/search/observation/{self.observation.pk}/fits-header/')
                self.assertContains(html_fits, 'HALLEY')
                for suffix in ('.fit', '.fits', '.hdr'):
                    response = self.client.get(f'/api/v1/observations/{self.observation.pk}/fits-header/')
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['file'], f'observation{suffix}')
                    base.with_suffix(suffix).unlink()
                html_label = self.client.get(f'/search/observation/{self.observation.pk}/pds-label/')
                self.assertContains(html_label, 'TARGET_NAME = HALLEY')

    def test_sidecars_reject_catalog_filenames_with_path_components(self):
        with TemporaryDirectory() as root:
            path = self.create_archive_record_path(root)
            path.with_suffix('.lbl').write_text('UNSAFE', encoding='ascii')
            self.archive_file.filename = '../../outside/observation.fit'
            self.archive_file.save(update_fields=['filename'])
            with override_settings(IHW_ARCHIVE_ROOT=root):
                response = self.client.get(f'/api/v1/observations/{self.observation.pk}/pds-label/')
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()['error']['code'], 'archive_unavailable')
                self.assertNotContains(response, 'UNSAFE', status_code=503)

    @skipUnless(Path('/proc/self/fd').is_dir(), 'requires Linux file descriptor inspection')
    def test_sidecar_requests_close_descriptors_on_success_and_missing(self):
        cards = ['SIMPLE  =                    T'.ljust(80), 'END'.ljust(80)]
        with TemporaryDirectory() as root:
            path = self.create_archive_record_path(root)
            path.with_suffix('.fit').write_bytes(''.join(cards).ljust(2880).encode('ascii'))
            with override_settings(IHW_ARCHIVE_ROOT=root):
                fits_url = f'/api/v1/observations/{self.observation.pk}/fits-header/'
                label_url = f'/api/v1/observations/{self.observation.pk}/pds-label/'
                self.assertEqual(self.client.get(fits_url).status_code, 200)
                self.assertEqual(self.client.get(label_url).status_code, 404)
                before = len(list(Path('/proc/self/fd').iterdir()))
                for _ in range(10):
                    self.assertEqual(self.client.get(fits_url).status_code, 200)
                    self.assertEqual(self.client.get(label_url).status_code, 404)
                self.assertEqual(len(list(Path('/proc/self/fd').iterdir())), before)

    def test_sidecar_handles_descriptor_exhaustion_as_unavailable(self):
        with TemporaryDirectory() as root:
            self.create_archive_record_path(root)
            with override_settings(IHW_ARCHIVE_ROOT=root):
                with patch('core.archive_files.os.dup', side_effect=OSError(errno.EMFILE, 'too many open files')):
                    response = self.client.get(f'/api/v1/observations/{self.observation.pk}/fits-header/')
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json()['error']['code'], 'archive_unavailable')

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

    def test_fits_header_api_preserves_cards_before_exact_end(self):
        cards = [
            'SIMPLE  =                    T'.ljust(80),
            "ENDTIME = '12:00'".ljust(80),
            "OBJECT  = 'HALLEY'".ljust(80),
            'END'.ljust(80),
        ]
        with TemporaryDirectory() as archive_root:
            path = self.create_archive_record_path(archive_root).with_suffix('.fit')
            path.write_bytes(''.join(cards).ljust(2880).encode('ascii'))
            with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                url = f'/api/v1/observations/{self.observation.pk}/fits-header/'
                response = assert_matches_contract(self, url, '/observations/{id}/fits-header/', 200)
                text = self.client.get(url, HTTP_ACCEPT='text/plain')

        self.assertEqual(response.json()['total_cards'], 4)
        self.assertEqual(response.json()['summary']['OBJECT'], 'HALLEY')
        self.assertEqual([card['text'] for card in response.json()['cards']],
                         [card.rstrip() for card in cards])
        self.assertEqual(text.status_code, 200)
        self.assertEqual(text.content.decode('utf-8').splitlines(), cards)

    def test_fits_header_api_parses_quoted_values_without_changing_cards(self):
        cards = [
            'SIMPLE  =                    T'.ljust(80),
            "OBJECT  = '1P/Halley' / comet".ljust(80),
            "OBSERVER= 'O''Brien / team' / comment".ljust(80),
            'BITPIX  = 16 / comment'.ljust(80),
            'END'.ljust(80),
        ]
        with TemporaryDirectory() as archive_root:
            path = self.create_archive_record_path(archive_root).with_suffix('.fit')
            path.write_bytes(''.join(cards).ljust(2880).encode('ascii'))
            with override_settings(IHW_ARCHIVE_ROOT=archive_root):
                url = f'/api/v1/observations/{self.observation.pk}/fits-header/'
                response = assert_matches_contract(self, url, '/observations/{id}/fits-header/', 200)
                text = self.client.get(url, HTTP_ACCEPT='text/plain')

        self.assertEqual(response.json()['summary']['OBJECT'], '1P/Halley')
        self.assertEqual(response.json()['summary']['OBSERVER'], "O'Brien / team")
        self.assertEqual(response.json()['summary']['BITPIX'], '16')
        self.assertEqual([card['text'] for card in response.json()['cards']],
                         [card.rstrip() for card in cards])
        self.assertEqual(text.status_code, 200)
        self.assertEqual(text.content.decode('utf-8').splitlines(), cards)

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

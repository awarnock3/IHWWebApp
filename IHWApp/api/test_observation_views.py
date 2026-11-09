from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from django.db import connection
from django.test import TransactionTestCase, override_settings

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

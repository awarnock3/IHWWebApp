import errno
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import jsonschema_rs
from django.db import connection
from django.core.cache import cache
from django.test import TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext

from core.models import IhwFileFilepath, IhwFilepath, IhwFiles, IhwNetwork, IhwSubnet

from .contract_testing import assert_matches_contract


class FileAPITests(TransactionTestCase):
    models = (IhwNetwork, IhwSubnet, IhwFiles, IhwFilepath, IhwFileFilepath)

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
        for model in reversed(self.models):
            model.objects.all().delete()
        network = IhwNetwork.objects.create(netnum=1, discipline='ASTR', name='Astrometry')
        subnet = IhwSubnet.objects.create(subnet='ASTR', subnet_name='Astrometry', discipline=network)
        self.file = IhwFiles.objects.create(
            filename='sample.fit', subnet=subnet, type='DATA',
            arch_ver='1', digest='a' * 32, filesize=4,
        )
        self.document = IhwFiles.objects.create(
            filename='document.fit', subnet=subnet, type='DOCUMENT',
            arch_ver='1', digest='b' * 32, filesize=4,
        )
        self.path = IhwFilepath.objects.create(dirpath='data')
        IhwFileFilepath.objects.create(fileid=self.file, filepathid=self.path)

    def test_file_search_and_evaluate_report_availability(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            (Path(root) / 'data').mkdir()
            (Path(root) / 'data' / 'sample.fit').write_bytes(b'data')
            params = {'filename': 'SAMPLE', 'file_type': 'data', 'network': 'ASTR'}
            response = self.client.get('/api/v1/files/', params)
            self.assertEqual(response.status_code, 200)
            item = response.json()['results'][0]
            self.assertEqual(response.json()['count'], 1)
            self.assertEqual(item['id'], self.file.pk)
            self.assertEqual(item['availability'], 'available')
            self.assertTrue(item['download'].endswith(f'/files/{self.file.pk}/download/'))
            post = self.client.post(
                '/api/v1/evaluate/', {'rule': 'GetFiles', 'parameters': params},
                content_type='application/json',
            )
            self.assertEqual(post.status_code, 200)
            self.assertEqual(post.json()['items'], response.json()['results'])
            spec = json.loads(self.client.get('/api/v1/openapi.json').content)
            schema = spec['paths']['/evaluate/']['post']['responses']['200']['content']['application/json']['schema']
            validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
            self.assertTrue(validator.is_valid(post.json()))
            self.assertEqual(self.client.get(f'/api/v1/files/{self.document.pk}/').status_code, 404)

    def test_download_uses_a_later_recorded_path_and_streams_bytes(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            alternative = IhwFilepath.objects.create(dirpath='other')
            IhwFileFilepath.objects.create(fileid=self.file, filepathid=alternative)
            (Path(root) / 'other').mkdir()
            (Path(root) / 'other' / 'sample.fit').write_bytes(b'data')
            response = self.client.get(f'/api/v1/files/{self.file.pk}/download/')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b''.join(response.streaming_content), b'data')
            self.assertIn('attachment;', response['Content-Disposition'])
            self.assertEqual(self.client.get(f'/api/v1/files/{self.document.pk}/download/').status_code, 404)

    def test_missing_and_unavailable_archive_are_distinct(self):
        with TemporaryDirectory() as root:
            with override_settings(IHW_ARCHIVE_ROOT=root):
                response = self.client.get(f'/api/v1/files/{self.file.pk}/')
                self.assertEqual(response.json()['availability'], 'missing')
                self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/download/').status_code, 404)
            with override_settings(IHW_ARCHIVE_ROOT=str(Path(root) / 'unmounted')):
                response = self.client.get(f'/api/v1/files/{self.file.pk}/')
                self.assertEqual(response.json()['availability'], 'unknown')
                self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/download/').status_code, 503)

    def test_traversal_and_symlink_paths_cannot_escape_archive(self):
        with TemporaryDirectory() as root, TemporaryDirectory() as outside:
            (Path(outside) / 'sample.fit').write_bytes(b'secret')
            (Path(root) / 'data').symlink_to(outside, target_is_directory=True)
            with override_settings(IHW_ARCHIVE_ROOT=root):
                response = self.client.get(f'/api/v1/files/{self.file.pk}/')
                self.assertEqual(response.json()['availability'], 'unknown')
                self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/download/').status_code, 503)
                self.path.dirpath = '../outside'
                self.path.save(update_fields=['dirpath'])
                self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/download/').status_code, 503)

    def test_no_catalog_path_and_non_regular_file_are_unknown(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            IhwFileFilepath.objects.all().delete()
            response = self.client.get(f'/api/v1/files/{self.file.pk}/')
            self.assertEqual(response.json()['availability'], 'unknown')
            IhwFileFilepath.objects.create(fileid=self.file, filepathid=self.path)
            (Path(root) / 'data' / 'sample.fit').mkdir(parents=True)
            response = self.client.get(f'/api/v1/files/{self.file.pk}/')
            self.assertEqual(response.json()['availability'], 'unknown')
            self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/download/').status_code, 503)

    def test_file_disappearance_is_rechecked_for_download(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            file_path = Path(root) / 'data' / 'sample.fit'
            file_path.parent.mkdir()
            file_path.write_bytes(b'data')
            self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/').json()['availability'], 'available')
            file_path.unlink()
            self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/download/').status_code, 404)

    def test_permission_error_is_unknown_even_if_another_path_is_missing(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            alternative = IhwFilepath.objects.create(dirpath='missing')
            IhwFileFilepath.objects.create(fileid=self.file, filepathid=alternative)
            real_open = os.open

            def restricted_open(path, flags, *args, **kwargs):
                if path == 'data':
                    raise PermissionError(errno.EACCES, 'Permission denied')
                return real_open(path, flags, *args, **kwargs)

            with patch('core.archive_files.os.open', side_effect=restricted_open):
                response = self.client.get(f'/api/v1/files/{self.file.pk}/')
                self.assertEqual(response.json()['availability'], 'unknown')
                self.assertEqual(self.client.get(f'/api/v1/files/{self.file.pk}/download/').status_code, 503)

    def test_pagination_projection_and_contract(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            response = assert_matches_contract(self, '/api/v1/files/?limit=1', '/files/', 200)
            self.assertEqual(response.json()['count'], 1)
            assert_matches_contract(self, f'/api/v1/files/{self.file.pk}/', '/files/{id}/', 200)
            response = self.client.get('/api/v1/files/', {'fields': 'filename'})
            self.assertEqual(set(response.json()['results'][0]), {'id', 'filename'})
            assert_matches_contract(self, '/api/v1/files/?fields=filename', '/files/', 200)
            self.assertEqual(self.client.get('/api/v1/files/', {'fields': 'invalid'}).status_code, 400)
            self.assertEqual(self.client.get('/api/v1/files/', {'file_id': '0'}).status_code, 400)
            with CaptureQueriesContext(connection) as captured:
                self.client.get('/api/v1/files/')
            self.assertLessEqual(len(captured), 3)

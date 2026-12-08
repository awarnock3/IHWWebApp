"""Tests for archive availability helpers."""
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase, override_settings

from core.archive_utils import (
    find_fits_header_file,
    find_pds_label_file,
    get_archive_status,
    is_archive_available,
)


class ArchiveAvailabilityTests(SimpleTestCase):
    def test_existing_directory_is_available(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            self.assertTrue(is_archive_available())
            self.assertEqual(
                get_archive_status(),
                {'available': True, 'root_path': root, 'configured': True},
            )

    def test_missing_directory_is_unavailable_but_configured(self):
        with override_settings(IHW_ARCHIVE_ROOT='/nonexistent/archive'):
            self.assertFalse(is_archive_available())
            self.assertEqual(
                get_archive_status(),
                {'available': False, 'root_path': '/nonexistent/archive', 'configured': True},
            )

    def test_a_file_is_not_an_archive_root(self):
        with TemporaryDirectory() as root:
            plain_file = Path(root) / 'file'
            plain_file.write_text('x')
            with override_settings(IHW_ARCHIVE_ROOT=str(plain_file)):
                self.assertFalse(is_archive_available())

    def test_empty_or_unset_root_is_unavailable(self):
        for value in ('', None):
            with self.subTest(root=value), override_settings(IHW_ARCHIVE_ROOT=value):
                self.assertFalse(is_archive_available())
        with override_settings(IHW_ARCHIVE_ROOT=None):
            self.assertEqual(
                get_archive_status(),
                {'available': False, 'root_path': None, 'configured': False},
            )


class SidecarLookupTests(SimpleTestCase):
    def test_fits_header_extensions_are_tried_in_priority_order(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            base = str(Path(root) / 'obs')
            self.assertIsNone(find_fits_header_file(base))
            Path(base + '.hdr').write_text('h')
            self.assertEqual(find_fits_header_file(base), base + '.hdr')
            Path(base + '.fits').write_text('h')
            self.assertEqual(find_fits_header_file(base), base + '.fits')
            Path(base + '.fit').write_text('h')
            self.assertEqual(find_fits_header_file(base), base + '.fit')

    def test_pds_label_lookup(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            base = str(Path(root) / 'obs')
            self.assertIsNone(find_pds_label_file(base))
            Path(base + '.lbl').write_text('l')
            self.assertEqual(find_pds_label_file(base), base + '.lbl')

    def test_lookups_return_none_when_archive_is_unavailable(self):
        with TemporaryDirectory() as root:
            base = str(Path(root) / 'obs')
            Path(base + '.fit').write_text('h')
            Path(base + '.lbl').write_text('l')
            with override_settings(IHW_ARCHIVE_ROOT='/nonexistent/archive'):
                self.assertIsNone(find_fits_header_file(base))
                self.assertIsNone(find_pds_label_file(base))

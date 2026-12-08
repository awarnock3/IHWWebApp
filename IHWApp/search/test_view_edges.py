"""Edge cases for the search views: form redirect, document helpers and
read-error handling."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.test import override_settings
from django.urls import reverse

from core.models import IhwFileFilepath
from search.test_views import FITS_CARDS, PDS_LABEL, SearchViewsTestCase
from search.views import build_display_path, get_app_documents, resolve_app_document_path


class SearchFormRedirectTests(SearchViewsTestCase):
    def test_every_optional_criterion_is_carried_to_the_results_url(self):
        response = self.client.post(reverse('search:search'), {
            'start_date': '1985-12-01', 'end_date': '1985-12-31',
            'networks': [self.amateur.pk, self.infrared.pk], 'observer': 'Alice',
            'min_solar_distance': '1.5', 'max_solar_distance': '3',
        })
        self.assertEqual(response.status_code, 302)
        parsed = urlparse(response.url)
        self.assertEqual(parsed.path, reverse('search:results'))
        query = {key: value[0] for key, value in parse_qs(parsed.query).items()}
        self.assertEqual(query['start_date'], '1985-12-01')
        self.assertEqual(query['end_date'], '1985-12-31')
        self.assertEqual(set(query['networks'].split(',')), {str(self.amateur.pk), str(self.infrared.pk)})
        self.assertEqual(query['observer'], 'Alice')
        self.assertEqual(query['min_solar_dist'], '1.5')
        self.assertEqual(query['max_solar_dist'], '3')

    def test_only_given_criteria_appear_in_the_results_url(self):
        response = self.client.post(reverse('search:search'), {'observer': 'Bob'})
        self.assertEqual(parse_qs(urlparse(response.url).query), {'observer': ['Bob']})


class DocumentHelperTests(SearchViewsTestCase):
    def test_missing_documents_root_lists_nothing(self):
        with override_settings(APP_DOCUMENTS_ROOT='/nonexistent/documents'):
            self.assertEqual(get_app_documents(), [])

    def test_hidden_files_are_not_listed(self):
        with TemporaryDirectory() as root, override_settings(APP_DOCUMENTS_ROOT=Path(root)):
            (Path(root) / 'visible.txt').write_text('v')
            (Path(root) / '.secret').write_text('s')
            (Path(root) / '.hidden').mkdir()
            (Path(root) / '.hidden' / 'inside.txt').write_text('i')
            self.assertEqual([d['relative_path'] for d in get_app_documents()], ['visible.txt'])

    def test_directories_are_not_documents(self):
        with TemporaryDirectory() as root, override_settings(APP_DOCUMENTS_ROOT=Path(root)):
            (Path(root) / 'sub').mkdir()
            from django.http import Http404
            with self.assertRaises(Http404):
                resolve_app_document_path('sub')

    def test_display_path_without_a_relative_part_is_the_alias(self):
        self.assertEqual(build_display_path('$ROOT'), '$ROOT')
        self.assertEqual(build_display_path('$ROOT', ''), '$ROOT')
        self.assertEqual(build_display_path('$ROOT', '/a/b.txt'), '$ROOT/a/b.txt')

    def test_unreadable_document_is_not_found(self):
        with TemporaryDirectory() as root, override_settings(APP_DOCUMENTS_ROOT=Path(root)):
            (Path(root) / 'doc.txt').write_text('text')
            with patch('search.views.read_text_file', side_effect=OSError('denied')):
                response = self.client.get(reverse('documentation-file', args=['doc.txt']))
        self.assertEqual(response.status_code, 404)


class ReadErrorTests(SearchViewsTestCase):
    def test_unreadable_pds_label_is_not_found(self):
        class Unreadable:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                raise OSError('denied')

        with self.archive(**{'one.lbl': PDS_LABEL}):
            with patch('search.views.open_archive_sidecar', return_value=('available', Unreadable(), 'one.lbl')):
                response = self.client.get(reverse('search:pds-label', args=[self.obs_one.pk]))
        self.assertEqual(response.status_code, 404)

    def test_unreadable_archive_file_is_not_found(self):
        document = self.make_file('notes.txt', self.amv, 'DOCUMENT')
        with self.archive(**{'notes.txt': 'text'}):
            with patch('search.views.TextIOWrapper', side_effect=OSError('denied')):
                response = self.client.get(reverse('file-viewer', args=[document.fileid]))
        self.assertEqual(response.status_code, 404)

    def test_text_files_page_survives_a_failing_path_lookup(self):
        self.make_file('notes.txt', self.amv, 'DOCUMENT')
        with patch.object(IhwFileFilepath.objects, 'filter', side_effect=RuntimeError('db')):
            response = self.client.get(reverse('text-files'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(all(doc.dirpath == '' for doc in response.context['documents']))

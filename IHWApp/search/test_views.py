"""Tests for the HTML search views: results, DataTables JSON, detail, sidecar
viewers, document viewers and the observatory page."""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.apps import apps
from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from core.models import (
    ApxIhwObscodes,
    IdxMetaAmvis,
    IdxMetaCommon,
    IdxMetaIrpol,
    IhwEphemeris,
    IhwFileFilepath,
    IhwFilepath,
    IhwFiles,
    IhwNetwork,
    IhwSubnet,
)

FITS_CARDS = ''.join([
    'SIMPLE  =                    T'.ljust(80),
    'BITPIX  =                   16'.ljust(80),
    'END'.ljust(80),
]).ljust(2880).encode('ascii')
PDS_LABEL = 'PDS_VERSION_ID = PDS3\nTARGET_NAME = HALLEY\nEND\n'
LONG_OBSERVER = 'Z' * 60
RANGE = {'start_date': '1985-12-01', 'end_date': '1985-12-31'}


class SearchViewsTestCase(TransactionTestCase):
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
        for model in reversed(self.models):
            model.objects.all().delete()
        self.amateur = IhwNetwork.objects.create(id=1, netnum=1, discipline='AMAT', name='Amateur')
        self.infrared = IhwNetwork.objects.create(id=2, netnum=2, discipline='IRSP', name='Infrared')
        self.amv = IhwSubnet.objects.create(subnet='AMV', subnet_name='Visual', discipline=self.amateur)
        self.irim = IhwSubnet.objects.create(subnet='IRIM', subnet_name='Imaging', discipline=self.infrared)
        self.directory = IhwFilepath.objects.create(dirpath='data')
        self.file_one = self.make_file('one.fit', self.amv, 'DATA')
        self.file_two = self.make_file('two.fit', self.irim, 'FITS')
        self.obs_one = self.make_observation(self.amateur, 7, 'Alice', self.file_one)
        self.obs_two = self.make_observation(self.infrared, 8, 'Bob', self.file_two)
        self.obs_three = self.make_observation(self.amateur, 9, LONG_OBSERVER, self.file_one)
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.file_one, date=self.obs_one.date_obs.date(),
            ra=Decimal('10.5'), decl=Decimal('-5.25'), r=Decimal('1.25'),
        )
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.file_one, date=self.obs_two.date_obs.date(),
            ra=Decimal('11.5'), decl=Decimal('-6.25'), r=Decimal('2.5'),
        )

    def make_file(self, name, subnet, file_type):
        archive_file = IhwFiles.objects.create(
            filename=name, subnet=subnet, type=file_type, arch_ver='1',
            digest=name.ljust(32, '0'), filesize=4,
        )
        IhwFileFilepath.objects.create(fileid=archive_file, filepathid=self.directory)
        return archive_file

    def make_observation(self, network, day, observer, archive_file):
        return IdxMetaCommon.objects.create(
            network=network, date_obs=datetime(1985, 12, day, 3, 15, tzinfo=timezone.utc),
            net_num=day, syscode='SYS01', observer=observer, note_flag=0,
            object='Halley', idxfileid=archive_file, linenum=day,
        )

    def archive(self, **files):
        """A temporary archive root with data/<name> files."""
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        (Path(root.name) / 'data').mkdir()
        for name, content in files.items():
            path = Path(root.name) / 'data' / name
            path.write_bytes(content if isinstance(content, bytes) else content.encode('ascii'))
        return override_settings(IHW_ARCHIVE_ROOT=root.name)


class SearchResultsViewTests(SearchViewsTestCase):
    def results(self, **params):
        return self.client.get(reverse('search:results'), {**RANGE, **params})

    def rows(self, **params):
        response = self.results(format='json', **params)
        self.assertEqual(response.status_code, 200, response.content[:200])
        return response.json()

    def test_html_results_page_lists_observations_and_counts(self):
        response = self.results()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_results'], 3)
        self.assertEqual(response.context['start_date'], '1985-12-01')

    def test_html_results_apply_network_observer_and_distance_filters(self):
        cases = (
            ({'networks': str(self.infrared.id)}, 1),
            ({'networks': 'abc,1'}, 2),
            ({'observer': 'ali'}, 1),
            ({'min_solar_dist': '2', 'max_solar_dist': '3'}, 1),
        )
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.results(**params).context['total_results'], expected)

    def test_dates_are_ignored_unless_both_are_given(self):
        response = self.client.get(reverse('search:results'), {'start_date': '1990-01-01'})
        self.assertEqual(response.context['total_results'], 3)

    def test_json_response_describes_each_observation(self):
        body = self.rows(draw='4')
        self.assertEqual((body['draw'], body['recordsTotal'], body['recordsFiltered']), (4, 3, 3))
        self.assertEqual([r['DT_RowId'] for r in body['data']],
                         [f'obs_{o.pk}' for o in (self.obs_three, self.obs_two, self.obs_one)])
        first = {r['DT_RowId']: r for r in body['data']}[f'obs_{self.obs_one.pk}']
        self.assertEqual(first['network_raw'], 'AMAT')
        self.assertEqual(first['subnet_raw'], 'AMV')
        self.assertEqual(first['file_type_raw'], 'DATA')
        self.assertEqual(first['filename'], 'one.fit')
        self.assertEqual(first['solar_dist'], '1.250 AU')
        self.assertEqual(first['position'], 'RA: 10.5000°, Dec: -5.2500°')
        self.assertIn(reverse('search:observation-detail', args=[self.obs_one.pk]), first['date'])

    def test_json_marks_missing_ephemeris_and_truncates_long_observers(self):
        row = {r['DT_RowId']: r for r in self.rows()['data']}[f'obs_{self.obs_three.pk}']
        self.assertEqual(row['position'], 'N/A')
        self.assertEqual(row['solar_dist'], 'N/A')
        self.assertIsNone(row['solar_dist_raw'])
        self.assertEqual(row['observer'], 'Z' * 50 + '...')

    def test_json_is_also_served_for_ajax_requests(self):
        response = self.client.get(reverse('search:results'), RANGE, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertIn('recordsTotal', response.json())

    def test_global_search_matches_observer_network_discipline_and_subnet(self):
        for term, expected in (('bob', 1), ('Amateur', 2), ('IRSP', 1), ('imag', 0), ('IRIM', 1), ('nobody', 0)):
            with self.subTest(term=term):
                body = self.rows(**{'search[value]': term})
                self.assertEqual(body['recordsFiltered'], expected)
                self.assertEqual(body['recordsTotal'], 3)

    def test_column_filters(self):
        cases = (
            ({'columns[0][search][value]': '1985-12-08'}, 1),
            ({'columns[0][search][value]': 'not-a-date'}, 3),
            ({'columns[1][search][value]': 'amat'}, 2),
            ({'columns[2][search][value]': 'irim'}, 1),
            ({'columns[3][search][value]': 'ali'}, 1),
            ({'columns[5][search][value]': '1-2'}, 1),
            ({'columns[5][search][value]': 'x-y'}, 3),
            ({'columns[5][search][value]': '5'}, 3),
            ({'columns[6][search][value]': 'fits'}, 1),
        )
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.rows(**params)['recordsFiltered'], expected)

    def test_ordering_by_each_sortable_column(self):
        for column in (0, 1, 2, 3, 5, 6):
            for direction in ('asc', 'desc'):
                with self.subTest(column=column, direction=direction):
                    body = self.rows(**{'order[0][column]': column, 'order[0][dir]': direction})
                    self.assertEqual(len(body['data']), 3)
        ascending = self.rows(**{'order[0][column]': 0, 'order[0][dir]': 'asc'})['data']
        self.assertEqual(ascending[0]['DT_RowId'], f'obs_{self.obs_one.pk}')
        self.assertEqual(len(self.rows(**{'order[0][column]': 4})['data']), 3)

    def test_pagination_window(self):
        body = self.rows(start='1', length='1')
        self.assertEqual(len(body['data']), 1)
        self.assertEqual(body['recordsTotal'], 3)

    def test_malformed_datatables_numbers_do_not_crash(self):
        for params in (
            {'draw': 'abc'}, {'start': 'abc'}, {'length': 'abc'},
            {'order[0][column]': 'abc'}, {'start': '-5'},
        ):
            with self.subTest(params=params):
                response = self.results(format='json', **params)
                self.assertLess(response.status_code, 500)

    def test_length_minus_one_returns_all_rows(self):
        # DataTables sends length=-1 for its "All" page-length option.
        body = self.rows(length='-1')
        self.assertEqual(len(body['data']), 3)

    def test_html_in_archive_names_is_escaped(self):
        self.amateur.name = '"><script>alert(1)</script>'
        self.amateur.save()
        self.amv.subnet_name = '"><b>x</b>'
        self.amv.save()
        for row in self.rows()['data']:
            markup = ''.join(row[key] for key in ('date', 'network', 'subnet', 'file_type'))
            self.assertNotIn('<script>', markup)
            self.assertNotIn('<b>', markup)
        amateur_row = next(r for r in self.rows()['data'] if r['network_raw'] == 'AMAT')
        self.assertIn('&lt;script&gt;', amateur_row['network'])


class ObservationDetailViewTests(SearchViewsTestCase):
    def test_detail_with_metadata_ephemeris_and_available_sidecars(self):
        IdxMetaAmvis.objects.create(meta_common=self.obs_one, magnitude=Decimal('5.1'))
        with self.archive(**{'one.fit': FITS_CARDS, 'one.lbl': PDS_LABEL}):
            response = self.client.get(reverse('search:observation-detail', args=[self.obs_one.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['archive_available'])
        self.assertTrue(response.context['has_fits'])
        self.assertTrue(response.context['has_pds_label'])
        self.assertEqual(response.context['ephemeris'].r, Decimal('1.25'))
        self.assertGreater(response.context['metadata_field_count'], 0)

    def test_detail_without_sidecars_or_metadata(self):
        with self.archive():
            response = self.client.get(reverse('search:observation-detail', args=[self.obs_two.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['has_fits'])
        self.assertFalse(response.context['has_pds_label'])
        self.assertNotIn('metadata_categories', response.context)

    def test_detail_when_archive_is_unavailable(self):
        with override_settings(IHW_ARCHIVE_ROOT='/nonexistent/archive/'):
            response = self.client.get(reverse('search:observation-detail', args=[self.obs_one.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['archive_available'])
        self.assertNotIn('file_paths', response.context)

    def test_unknown_observation_is_not_found(self):
        self.assertEqual(self.client.get(reverse('search:observation-detail', args=[999999])).status_code, 404)


class SidecarViewTests(SearchViewsTestCase):
    def fits(self, pk):
        return self.client.get(reverse('search:fits-header', args=[pk]))

    def label(self, pk):
        return self.client.get(reverse('search:pds-label', args=[pk]))

    def test_fits_header_page_shows_cards(self):
        with self.archive(**{'one.fit': FITS_CARDS}):
            response = self.fits(self.obs_one.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_cards'], 3)
        self.assertEqual(response.context['fits_filename'], 'one.fit')

    def test_pds_label_page_numbers_each_line(self):
        with self.archive(**{'one.lbl': PDS_LABEL}):
            response = self.label(self.obs_one.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['label_lines'][0], {'line_num': 1, 'text': 'PDS_VERSION_ID = PDS3'})
        self.assertEqual(response.context['total_lines'], 4)
        self.assertEqual(response.context['label_filename'], 'one.lbl')

    def test_missing_sidecar_is_not_found(self):
        with self.archive():
            self.assertEqual(self.fits(self.obs_one.pk).status_code, 404)
            self.assertEqual(self.label(self.obs_one.pk).status_code, 404)

    def test_unknown_observation_is_not_found(self):
        with self.archive():
            self.assertEqual(self.fits(999999).status_code, 404)
            self.assertEqual(self.label(999999).status_code, 404)

    def test_unavailable_archive_is_not_found(self):
        with override_settings(IHW_ARCHIVE_ROOT='/nonexistent/archive/'):
            self.assertEqual(self.fits(self.obs_one.pk).status_code, 404)
            self.assertEqual(self.label(self.obs_one.pk).status_code, 404)

    def test_observation_without_a_file_is_not_found(self):
        fileless = IdxMetaCommon.objects.create(
            network=self.amateur, date_obs=datetime(1985, 12, 10, tzinfo=timezone.utc),
            net_num=10, syscode='S', observer='X', note_flag=0, object='Halley',
            idxfileid=None, linenum=10,
        )
        with self.archive():
            self.assertEqual(self.fits(fileless.pk).status_code, 404)
            self.assertEqual(self.label(fileless.pk).status_code, 404)

    def test_unreadable_fits_header_is_not_found(self):
        with self.archive(**{'one.fit': FITS_CARDS}):
            with patch('search.views.read_fits_header_stream', side_effect=ValueError('bad header')):
                self.assertEqual(self.fits(self.obs_one.pk).status_code, 404)


class TextFilesAndFileViewerTests(SearchViewsTestCase):
    def setUp(self):
        super().setUp()
        self.document = self.make_file('notes.txt', self.amv, 'DOCUMENT')
        self.orphan = IhwFiles.objects.create(
            filename='orphan.txt', subnet=self.irim, type='DOCUMENT', arch_ver='1',
            digest='o' * 32, filesize=1,
        )

    def test_text_files_lists_documents_with_directory_and_filter_options(self):
        with self.archive():
            response = self.client.get(reverse('text-files'))
        self.assertEqual(response.status_code, 200)
        by_name = {doc.filename: doc for doc in response.context['documents']}
        self.assertEqual(set(by_name), {'notes.txt', 'orphan.txt'})
        self.assertEqual(by_name['notes.txt'].dirpath, 'data')
        self.assertEqual(by_name['orphan.txt'].dirpath, '')
        self.assertEqual(response.context['network_options'], ['AMAT', 'IRSP'])
        self.assertEqual(response.context['subnet_options'], ['AMV', 'IRIM'])
        self.assertEqual(response.context['total_documents'], 2)

    def test_file_viewer_shows_text_content(self):
        with self.archive(**{'notes.txt': 'line one\nline two'}):
            response = self.client.get(reverse('file-viewer', args=[self.document.fileid]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['file_content'], 'line one\nline two')
        self.assertEqual(response.context['total_lines'], 2)
        self.assertEqual(response.context['full_path_display'], '$ARCHIVE_ROOT/data/notes.txt')

    def test_file_viewer_not_found_cases(self):
        with self.archive():
            for file_id in (999999, self.orphan.fileid, self.document.fileid):
                with self.subTest(file_id=file_id):
                    self.assertEqual(self.client.get(reverse('file-viewer', args=[file_id])).status_code, 404)
        with override_settings(IHW_ARCHIVE_ROOT='/nonexistent/archive/'):
            self.assertEqual(self.client.get(reverse('file-viewer', args=[self.document.fileid])).status_code, 404)


class ObservatoryDetailViewTests(SearchViewsTestCase):
    def test_unknown_observatory_is_not_found(self):
        self.assertEqual(self.client.get(reverse('search:observatory-detail', args=[999999])).status_code, 404)

    def test_observatory_without_observations_has_empty_counts(self):
        observatory = ApxIhwObscodes.objects.create(system='ABC', observatory='Observatory One')
        response = self.client.get(reverse('search:observatory-detail', args=[observatory.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['observation_counts'], {'by_network': [], 'total': 0})

    def test_observatory_counts_polarimetry_observations(self):
        observatory = ApxIhwObscodes.objects.create(system='ABC', observatory='Observatory One')
        IdxMetaIrpol.objects.create(meta_common=self.obs_two, observatory_id=observatory.pk)
        response = self.client.get(reverse('search:observatory-detail', args=[observatory.pk]))
        self.assertEqual(response.context['observation_counts']['total'], 1)
        self.assertEqual(response.context['observation_counts']['by_network'][0]['code'], 'IRPOL')

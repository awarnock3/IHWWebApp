"""Edge-case tests for core models, FITS parsing, archive access, the Halley
Tracker template tag and the observation query builder."""
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.apps import apps
from django.db import connection
from django.template import Context, Template
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from core.archive_files import open_archive_file, open_archive_sidecar, open_catalog_file
from core.fits_utils import read_fits_header, read_fits_header_stream
from core.models import (
    ApxIhwObscodes,
    IdxMetaAmvis,
    IdxMetaCommon,
    IhwEphemeris,
    IhwFileFilepath,
    IhwFilepath,
    IhwFiles,
    IhwNetwork,
    IhwSubnet,
    get_discipline_metadata,
    get_discipline_metadata_model,
)
from core.observation_queries import get_observation_queryset
from search.forms import ObservationSearchForm


def fits_block(*cards):
    return ''.join(card.ljust(80) for card in cards).ljust(2880).encode('ascii')


class FitsStreamTests(SimpleTestCase):
    def test_valid_header_returns_cards_through_end(self):
        cards = read_fits_header_stream(BytesIO(fits_block('SIMPLE  =                    T', 'END')))
        self.assertEqual(len(cards), 2)
        self.assertTrue(cards[0].startswith('SIMPLE'))

    def test_header_must_start_with_simple(self):
        with self.assertRaisesRegex(ValueError, 'valid FITS'):
            read_fits_header_stream(BytesIO(fits_block('BITPIX  =  16', 'END')))

    def test_header_without_end_card_is_incomplete(self):
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            read_fits_header_stream(BytesIO(fits_block('SIMPLE  =                    T')))

    def test_empty_and_truncated_streams_are_rejected(self):
        for data in (b'', b'SIMPLE'):
            with self.subTest(size=len(data)), self.assertRaisesRegex(ValueError, 'empty|not a FITS'):
                read_fits_header_stream(BytesIO(data))

    def test_read_fits_header_opens_a_path(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'x.fit'
            path.write_bytes(fits_block('SIMPLE  =                    T', 'END'))
            self.assertEqual(len(read_fits_header(str(path))), 2)


class HalleyTrackerTagTests(SimpleTestCase):
    def render(self):
        return Template('{% load halley_tracker_embed %}{% halley_tracker_embed %}').render(Context({}))

    def test_unavailable_notice_is_rendered_as_markup_not_escaped_text(self):
        with patch('core.templatetags.halley_tracker_embed.halley_tracker_html', None):
            html = self.render()
        self.assertIn('<section class="halley-tracker">', html)
        self.assertNotIn('&lt;', html)

    def test_installed_tracker_output_is_passed_through(self):
        def tracker(cached_only=False):
            return f'tracker cached_only={cached_only}'

        with patch('core.templatetags.halley_tracker_embed.halley_tracker_html', tracker):
            self.assertEqual(self.render(), 'tracker cached_only=False')


class SearchFormRangeTests(SimpleTestCase):
    def test_minimum_solar_distance_above_maximum_is_rejected(self):
        form = ObservationSearchForm(data={
            'start_date': '1986-02-01', 'end_date': '1986-02-28',
            'min_solar_distance': '3', 'max_solar_distance': '1',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('Minimum solar distance', str(form.errors))

    def test_equal_or_ordered_solar_distances_are_accepted(self):
        for low, high in (('1', '3'), ('2', '2')):
            form = ObservationSearchForm(data={
                'start_date': '1986-02-01', 'end_date': '1986-02-28',
                'min_solar_distance': low, 'max_solar_distance': high,
            })
            self.assertTrue(form.is_valid(), (low, high))


class CoreDataTestCase(TransactionTestCase):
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
        for model in reversed(self.models):
            model.objects.all().delete()
        self.network = IhwNetwork.objects.create(id=1, netnum=1, discipline='AMAT', name='Amateur')
        self.subnet = IhwSubnet.objects.create(subnet='AMV', subnet_name='Visual', discipline=self.network)
        self.directory = IhwFilepath.objects.create(dirpath='data')
        self.file = IhwFiles.objects.create(
            filename='obs.fit', subnet=self.subnet, type='DATA', arch_ver='1',
            digest='a' * 32, filesize=4,
        )

    def observation(self, day=7, file=None, **extra):
        return IdxMetaCommon.objects.create(
            network=self.network, date_obs=datetime(1985, 12, day, 3, 15, tzinfo=timezone.utc),
            net_num=day, syscode='SYS01', observer='Alice', note_flag=0, object='Halley',
            idxfileid=file, linenum=day, **extra,
        )


class ModelHelperTests(CoreDataTestCase):
    def test_string_representations(self):
        self.assertEqual(str(ApxIhwObscodes(observatory='Mauna Kea', location='Hawaii')), 'Mauna Kea (Hawaii)')
        self.assertEqual(str(ApxIhwObscodes(observatory='Mauna Kea')), 'Mauna Kea')
        self.assertEqual(str(self.subnet), 'Visual')
        self.assertEqual(str(IhwSubnet(subnet='XYZ', subnet_name=None)), 'XYZ')
        self.assertEqual(str(self.directory), 'data')

    def test_full_path_uses_the_archive_root_when_a_path_is_cataloged(self):
        self.assertIsNone(self.file.get_full_path())
        IhwFileFilepath.objects.create(fileid=self.file, filepathid=self.directory)
        with override_settings(IHW_ARCHIVE_ROOT='/archive/'):
            self.assertEqual(self.file.get_full_path(), '/archive/data/obs.fit')

    def test_absolute_url_points_at_the_html_detail_page(self):
        observation = self.observation(file=self.file)
        self.assertEqual(observation.get_absolute_url(), f'/search/observation/{observation.pk}/')

    def test_position_and_solar_distance_displays(self):
        observation = self.observation(file=self.file)
        self.assertEqual(observation.get_position_display(), 'Position not available')
        self.assertEqual(observation.get_solar_distance_display(), 'N/A')
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.file, date=observation.date_obs.date(),
            ra=Decimal('10.5'), decl=Decimal('-5.25'), r=Decimal('1.25'),
        )
        self.assertEqual(observation.get_position_display(), 'RA: 10.5000°, Dec: -5.2500°')
        self.assertEqual(observation.get_solar_distance_display(), '1.250 AU')

    def test_discipline_metadata_lookup_edge_cases(self):
        fileless = self.observation()
        self.assertIsNone(get_discipline_metadata_model(fileless))
        self.assertIsNone(get_discipline_metadata(fileless))
        backed = self.observation(day=8, file=self.file)
        self.assertIs(get_discipline_metadata_model(backed), IdxMetaAmvis)
        self.assertIsNone(get_discipline_metadata(backed))
        row = IdxMetaAmvis.objects.create(meta_common=backed, magnitude=Decimal('5.1'))
        self.assertEqual(get_discipline_metadata(backed), row)


class ArchiveAccessEdgeTests(CoreDataTestCase):
    def test_unset_root_is_unknown_everywhere(self):
        IhwFileFilepath.objects.create(fileid=self.file, filepathid=self.directory)
        with override_settings(IHW_ARCHIVE_ROOT=''):
            self.assertEqual(open_catalog_file(self.file), ('unknown', None))
            self.assertEqual(open_archive_file(self.file, 'data'), ('unknown', None))
            self.assertEqual(open_archive_sidecar(self.file, 'data/obs.fit', ('.fit',)), ('unknown', None, None))

    def test_unopenable_root_is_unknown_everywhere(self):
        IhwFileFilepath.objects.create(fileid=self.file, filepathid=self.directory)
        with override_settings(IHW_ARCHIVE_ROOT='/nonexistent/archive'):
            self.assertEqual(open_catalog_file(self.file), ('unknown', None))
            self.assertEqual(open_archive_file(self.file, 'data'), ('unknown', None))
            self.assertEqual(open_archive_sidecar(self.file, 'data/obs.fit', ('.fit',)), ('unknown', None, None))

    def test_file_without_cataloged_paths_is_unknown(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            self.assertEqual(open_catalog_file(self.file), ('unknown', None))

    def test_unsafe_catalog_filenames_are_unknown(self):
        IhwFileFilepath.objects.create(fileid=self.file, filepathid=self.directory)
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            for name in ('..', '', 'a/b', 'a\x00b'):
                with self.subTest(filename=name):
                    self.file.filename = name
                    self.assertEqual(open_catalog_file(self.file), ('unknown', None))
                    self.assertEqual(
                        open_archive_sidecar(self.file, f'data/{name}', ('.fit',)), ('unknown', None, None),
                    )

    def test_sidecar_without_a_relative_path_is_missing(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            self.assertEqual(open_archive_sidecar(self.file, None, ('.fit',)), ('missing', None, None))

    def test_absolute_sidecar_path_is_rejected(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            self.assertEqual(
                open_archive_sidecar(self.file, '/data/obs.fit', ('.fit',)), ('unknown', None, None),
            )

    def test_sidecar_stops_at_the_first_unreadable_candidate(self):
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            (Path(root) / 'data').mkdir()
            with patch('core.archive_files._open_regular_file', return_value=('unknown', None)):
                self.assertEqual(
                    open_archive_sidecar(self.file, 'data/obs.fit', ('.fit', '.fits')), ('unknown', None, None),
                )

    def test_catalog_open_reports_unknown_if_any_path_is_unreadable_and_none_has_the_file(self):
        other = IhwFilepath.objects.create(dirpath='other')
        IhwFileFilepath.objects.create(fileid=self.file, filepathid=self.directory)
        IhwFileFilepath.objects.create(fileid=self.file, filepathid=other)
        with TemporaryDirectory() as root, override_settings(IHW_ARCHIVE_ROOT=root):
            (Path(root) / 'data').mkdir()
            (Path(root) / 'other').mkdir()
            self.assertEqual(open_catalog_file(self.file), ('missing', None))
            calls = iter([('missing', None), ('unknown', None)])
            with patch('core.archive_files._open_regular_file', side_effect=lambda *a: next(calls)):
                self.assertEqual(open_catalog_file(self.file), ('unknown', None))


class SolarDistanceFilterTests(CoreDataTestCase):
    def test_unparseable_solar_distance_limits_are_ignored_but_still_need_ephemeris(self):
        with_ephemeris = self.observation(day=7, file=self.file)
        self.observation(day=8, file=self.file)
        IhwEphemeris.objects.create(
            comet='Halley', fileid=self.file, date=with_ephemeris.date_obs.date(),
            ra=Decimal('1'), decl=Decimal('1'), r=Decimal('1.25'),
        )
        for low, high in (('abc', None), (None, 'xyz'), ('abc', 'xyz')):
            with self.subTest(low=low, high=high):
                queryset = get_observation_queryset(min_solar_distance=low, max_solar_distance=high)
                self.assertEqual([o.pk for o in queryset], [with_ephemeris.pk])

    def test_valid_limits_filter_by_distance(self):
        near = self.observation(day=7, file=self.file)
        far = self.observation(day=8, file=self.file)
        for observation, distance in ((near, '1.0'), (far, '3.0')):
            IhwEphemeris.objects.create(
                comet='Halley', fileid=self.file, date=observation.date_obs.date(),
                ra=Decimal('1'), decl=Decimal('1'), r=Decimal(distance),
            )
        self.assertEqual([o.pk for o in get_observation_queryset(min_solar_distance='2')], [far.pk])
        self.assertEqual([o.pk for o in get_observation_queryset(max_solar_distance='2')], [near.pk])

"""Tests for the metadata display helpers in core.models."""
from collections import OrderedDict
from decimal import Decimal

from django.apps import apps
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase

from core.models import (
    ApxIhwObscodes,
    IdxMetaAmvis,
    IdxMetaIrim,
    categorize_metadata_fields,
    format_metadata_fields,
    format_metadata_value,
    get_comprehensive_field_labels,
)


class FormatMetadataFieldsTests(SimpleTestCase):
    def test_no_metadata_gives_an_empty_list(self):
        self.assertEqual(format_metadata_fields(None), [])

    def test_only_populated_fields_are_listed_with_labels(self):
        metadata = IdxMetaAmvis(magnitude=Decimal('5.1'), tail_len=3, mag_comment='', aperture=None)
        rows = dict(format_metadata_fields(metadata))
        self.assertEqual(rows['Tail Length'], 3)
        self.assertEqual(rows['Magnitude'], Decimal('5.1'))
        self.assertNotIn('Magnitude Comment', rows)
        self.assertNotIn('Aperture', rows)
        self.assertFalse({'Id', 'Meta Common'} & set(rows))


class FieldLabelTests(SimpleTestCase):
    def test_comprehensive_labels_cover_the_common_fields(self):
        labels = get_comprehensive_field_labels()
        self.assertIsInstance(labels, dict)
        self.assertGreater(len(labels), 250)
        self.assertEqual(labels['lambda_eff'], 'Effective Wavelength (μm)')
        self.assertTrue(all(isinstance(v, str) and v for v in labels.values()))


class CategorizeMetadataFieldsTests(SimpleTestCase):
    def test_no_metadata_gives_an_empty_mapping(self):
        result = categorize_metadata_fields(None)
        self.assertIsInstance(result, OrderedDict)
        self.assertEqual(len(result), 0)

    def test_fields_are_grouped_and_leftovers_go_to_other(self):
        metadata = IdxMetaAmvis(
            instrument='Refractor', aperture=Decimal('80'), magnitude=Decimal('5.1'),
            coma_maj=2, power=3,
        )
        result = categorize_metadata_fields(metadata)
        self.assertEqual(
            [name for name, _, _ in result['Instrument & Telescope']], ['instrument', 'aperture'],
        )
        self.assertEqual([name for name, _, _ in result['Photometry & Magnitude']], ['magnitude'])
        other = {name for name, _, _ in result['Other']}
        self.assertEqual(other, {'coma_maj', 'power'})
        self.assertNotIn('Field of View', result)

    def test_each_entry_is_name_label_value(self):
        result = categorize_metadata_fields(IdxMetaIrim(filter='K', flux_unit='Jy'))
        entries = [entry for group in result.values() for entry in group]
        self.assertIn(('filter', 'Filter', 'K'), [(n, label, v) for n, label, v in entries])
        for name, label, value in entries:
            self.assertIsInstance(label, str)
            self.assertIsNotNone(value)


class FormatMetadataValueTests(SimpleTestCase):
    def check(self, field, value, expected):
        self.assertEqual(format_metadata_value(field, value, None), expected, field)

    def test_booleans_and_flags(self):
        self.check('anything', True, 'Yes')
        self.check('anything', False, 'No')
        for field in ('calibration_flag', 'hypsen', 'hypersense', 'guiding', 'dark_adapt'):
            self.check(field, 'Y', 'Yes')
            self.check(field, 'y', 'Yes')
            self.check(field, 'N', 'No')
            self.check(field, 'n', 'No')
            self.check(field, 'U', 'Unknown')
            self.check(field, 'Q', 'Q')

    def test_floats_use_field_specific_precision(self):
        self.check('crval1', 12.345678, '12.3457')
        self.check('wavelength', 0.5, '0.500')
        self.check('flux_density', 1.23456, '1.235')
        self.check('exposure', 1.239, '1.24')

    def test_other_values_are_stringified(self):
        self.check('filter', 'K', 'K')
        self.check('count', 7, '7')

    def test_observer_ids_are_labelled(self):
        self.check('observer_id', 42, 'Observer #42')


class ObservatoryValueTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.schema_editor() as editor:
            editor.create_model(ApxIhwObscodes)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            editor.delete_model(ApxIhwObscodes)
        super().tearDownClass()

    def setUp(self):
        ApxIhwObscodes.objects.all().delete()

    def test_observatory_id_becomes_a_link_with_location(self):
        site = ApxIhwObscodes.objects.create(system='A', observatory='Mauna Kea', location='Hawaii')
        html = format_metadata_value('observatory_id', site.pk, None)
        self.assertIn(f'/search/observatory/{site.pk}/', html)
        self.assertIn('Mauna Kea (Hawaii)', html)

    def test_observatory_without_location_and_with_markup_is_escaped(self):
        site = ApxIhwObscodes.objects.create(system='A', observatory='<b>Odd</b>')
        html = format_metadata_value('observatory_id', site.pk, None)
        self.assertIn('&lt;b&gt;Odd&lt;/b&gt;', html)
        self.assertNotIn('(', html.split('>', 1)[1])

    def test_unknown_observatory_falls_back_to_its_number(self):
        self.assertEqual(format_metadata_value('observatory_id', 999, None), 'Observatory #999')

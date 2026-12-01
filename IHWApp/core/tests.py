"""
Unit tests for IHW core models
"""
from django.test import TestCase
from datetime import datetime, date
from io import BytesIO
from core.fits_utils import get_header_summary, read_fits_header_stream
from core.models import (
    IhwNetwork, IhwSubnet, IhwFiles, IhwFilepath,
    IhwFileFilepath, IhwEphemeris, IdxMetaCommon, IdxMetaIrpol
)


class IhwNetworkModelTest(TestCase):
    """Tests for IhwNetwork model"""
    
    def test_network_str_representation(self):
        """Test string representation of network"""
        network = IhwNetwork(
            id=1,
            netnum=1,
            discipline='ASTR',
            name='Astrometry'
        )
        self.assertEqual(str(network), 'Astrometry (ASTR)')


class IhwEphemerisModelTest(TestCase):
    """Tests for IhwEphemeris model"""
    
    def test_ephemeris_str_representation(self):
        """Test string representation of ephemeris"""
        ephem = IhwEphemeris(
            comet='Halley',
            date=date(1986, 2, 9),
            hour=12.5
        )
        self.assertEqual(str(ephem), 'Halley @ 1986-02-09 12.5h')
    
    def test_ephemeris_str_with_no_hour(self):
        """Test string representation when hour is None"""
        ephem = IhwEphemeris(
            comet='Halley',
            date=date(1986, 2, 9),
            hour=None
        )
        self.assertEqual(str(ephem), 'Halley @ 1986-02-09 0.0h')


class IhwFilesModelTest(TestCase):
    """Tests for IhwFiles model"""
    
    def test_files_str_representation(self):
        """Test string representation of file"""
        file = IhwFiles(filename='test.fit')
        self.assertEqual(str(file), 'test.fit')


class IdxMetaCommonModelTest(TestCase):
    """Tests for IdxMetaCommon model"""
    
    def test_has_file_with_file(self):
        """Test has_file returns True when file exists"""
        network = IhwNetwork(id=1, netnum=1, discipline='ASTR', name='Astrometry')
        file = IhwFiles(fileid=1, filename='test.fit')
        
        obs = IdxMetaCommon(
            network=network,
            date_obs=datetime(1986, 2, 9, 12, 0),
            idxfileid=file,
            observer='Test Observer'
        )
        self.assertTrue(obs.has_file())
    
    def test_has_file_without_file(self):
        """Test has_file returns False when no file"""
        network = IhwNetwork(id=1, netnum=1, discipline='ASTR', name='Astrometry')
        
        obs = IdxMetaCommon(
            network=network,
            date_obs=datetime(1986, 2, 9, 12, 0),
            idxfileid=None,
            observer='Test Observer'
        )
        self.assertFalse(obs.has_file())
    
    def test_str_representation(self):
        """Test string representation of observation"""
        network = IhwNetwork(id=1, netnum=1, discipline='ASTR', name='Astrometry')
        obs = IdxMetaCommon(
            network=network,
            date_obs=datetime(1986, 2, 9, 12, 30),
            observer='Test Observer'
        )
        expected = '1986-02-09 12:30 - ASTR - Test Observer'
        self.assertEqual(str(obs), expected)


class IdxMetaIrpolModelTest(TestCase):
    """Regression tests for schema-backed metadata models"""

    def test_irpol_model_matches_schema_columns(self):
        """IRPOL should only expose columns that exist in the legacy schema."""
        concrete_fields = [
            field.name for field in IdxMetaIrpol._meta.concrete_fields
        ]
        self.assertEqual(
            concrete_fields,
            ['id', 'meta_common', 'syscode', 'observatory_id'],
        )


class FitsHeaderTest(TestCase):
    def test_summary_parses_quoted_values_and_comments(self):
        cases = (
            ("OBJECT  = '1P/Halley' / comet", 'OBJECT', '1P/Halley'),
            ("OBSERVER= 'O''Brien / team' / comment", 'OBSERVER', "O'Brien / team"),
            ("OBJECT  = '1P/Halley'", 'OBJECT', '1P/Halley'),
            ("OBJECT  = '''quoted''' / comment", 'OBJECT', "'quoted'"),
            ("OBJECT  = '''' / comment", 'OBJECT', "'"),
            ("OBJECT  = '' / comment", 'OBJECT', ''),
            ("OBJECT  = '  HALLEY  ' / comment", 'OBJECT', 'HALLEY'),
            ("BITPIX  = 16 / comment", 'BITPIX', '16'),
            ("NAXIS   = 0", 'NAXIS', '0'),
            ("OBSERVER= O'Brien / comment", 'OBSERVER', "O'Brien"),
            ("EMPTY   = / comment", 'EMPTY', ''),
            ("EMPTY   =", 'EMPTY', ''),
        )
        for card, key, expected in cases:
            with self.subTest(card=card):
                self.assertEqual(get_header_summary([card.ljust(80), 'END'.ljust(80)])[key], expected)

    def test_exact_end_card_terminates_reading_and_summary(self):
        cards = [
            'SIMPLE  =                    T'.ljust(80),
            "ENDTIME = '12:00'".ljust(80),
            'END1    =                    1'.ljust(80),
            'END     =                    2'.ljust(80),
            ' END'.ljust(80),
            'end'.ljust(80),
            "OBJECT  = 'HALLEY'".ljust(80),
            'END'.ljust(80),
            "OBSERVER= 'AFTER'".ljust(80),
        ]
        stream = BytesIO(''.join(cards).ljust(2880).encode('ascii'))
        self.assertEqual(read_fits_header_stream(stream), cards[:8])
        summary = get_header_summary(cards)
        self.assertEqual(summary['ENDTIME'], '12:00')
        self.assertEqual(summary['OBJECT'], 'HALLEY')
        self.assertNotIn('OBSERVER', summary)

    def test_end_lookalikes_do_not_terminate_incomplete_header(self):
        for lookalike in ('ENDTIME', 'END1', 'END     = 2', ' END', 'end'):
            with self.subTest(lookalike=lookalike):
                header = 'SIMPLE  =                    T'.ljust(80) + lookalike.ljust(80)
                stream = BytesIO(header.ljust(2880).encode('ascii'))
                with self.assertRaisesRegex(ValueError, 'no END card found'):
                    read_fits_header_stream(stream)

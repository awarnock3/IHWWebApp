from datetime import date, datetime, timezone
import time
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase

from core.models import (
    ApxIhwObscodes, IdxMetaCommon, IhwEphemeris, IhwFileFilepath,
    IhwFiles, IhwFilepath, IhwNetwork, IhwSubnet,
)
from .contract_testing import assert_matches_contract


class StatisticsAPITests(TransactionTestCase):
    models = (
        IhwNetwork, IhwSubnet, IhwFiles, IhwFilepath, IhwFileFilepath,
        IhwEphemeris, IdxMetaCommon, ApxIhwObscodes,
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
        for model in reversed(self.models):
            model.objects.all().delete()
        self.addCleanup(cache.clear)
        self.amat = IhwNetwork.objects.create(netnum=1, discipline='AMAT', name='Amateur')
        self.lspn = IhwNetwork.objects.create(netnum=2, discipline='LSPN', name='Large Scale')
        IhwNetwork.objects.create(netnum=3, discipline='EMPTY', name='Empty')
        amat_subnet = IhwSubnet.objects.create(subnet='AMV', discipline=self.amat)
        lspn_subnet = IhwSubnet.objects.create(subnet='LSPN', discipline=self.lspn)
        self.first = IhwFiles.objects.create(
            filename='a.fit', subnet=amat_subnet, type='FITS',
            arch_ver='1', digest='a' * 32, filesize=10,
        )
        self.second = IhwFiles.objects.create(
            filename='b.fit', subnet=lspn_subnet, type='FITS',
            arch_ver='1', digest='b' * 32, filesize=20,
        )
        IhwFiles.objects.create(
            filename='unused.fit', subnet=amat_subnet, type='FITS',
            arch_ver='1', digest='c' * 32, filesize=30,
        )
        for path in ('one', 'two'):
            IhwFileFilepath.objects.create(
                fileid=self.first, filepathid=IhwFilepath.objects.create(dirpath=path),
            )
        for network, file, observer, dt, line in (
            (self.amat, self.first, 'Alice', datetime(1985, 12, 31, 23, tzinfo=timezone.utc), 1),
            (self.amat, self.first, 'Alice', datetime(1986, 1, 1, 1, tzinfo=timezone.utc), 2),
            (self.lspn, self.second, 'Alice', datetime(1986, 1, 1, 2, tzinfo=timezone.utc), 3),
            (self.lspn, self.second, 'Bob', datetime(1986, 1, 7, 1, tzinfo=timezone.utc), 4),
            (self.amat, None, 'Fileless', datetime(1987, 1, 1, tzinfo=timezone.utc), 5),
        ):
            IdxMetaCommon.objects.create(
                network=network, idxfileid=file, observer=observer, date_obs=dt,
                net_num=line, syscode='SYS', note_flag=0, object='Halley', linenum=line,
            )
        IhwEphemeris.objects.create(fileid=self.first, comet='Halley', date=date(1986, 2, 9), r=0.58)
        IhwEphemeris.objects.create(fileid=self.second, comet='GZ', date=date(1986, 1, 1), r=0.1)
        ApxIhwObscodes.objects.create(system='ABC', observatory='Observatory')

    def test_summary_counts_unique_archive_files_and_file_backed_observations(self):
        response = assert_matches_contract(self, '/api/v1/stats/summary/', '/stats/summary/', 200)
        body = response.json()
        self.assertEqual(body['total_observations'], 4)
        self.assertEqual(body['total_files'], 3)
        self.assertEqual(body['networks'], 3)
        self.assertEqual(body['subnets'], 2)
        self.assertEqual(body['observers'], 2)
        self.assertEqual(body['observatories'], 1)
        self.assertEqual(body['date_range'], {'first': '1985-12-31', 'last': '1986-01-07'})
        self.assertEqual(body['perihelion_date'], '1986-02-09')
        self.assertEqual(body['peak_observation_date'], '1986-01-01')
        self.assertEqual(body['observations_by_network'], {'AMAT': 2, 'LSPN': 2, 'EMPTY': 0})

    def test_network_counts_include_unobserved_files_and_empty_networks(self):
        response = assert_matches_contract(self, '/api/v1/stats/by-network/', '/stats/by-network/', 200)
        rows = {row['network']['code']: row for row in response.json()['networks']}
        self.assertEqual((rows['AMAT']['observation_count'], rows['AMAT']['file_count'],
                          rows['AMAT']['observer_count']), (2, 2, 1))
        self.assertEqual((rows['LSPN']['observation_count'], rows['LSPN']['file_count'],
                          rows['LSPN']['observer_count']), (2, 1, 2))
        self.assertEqual(rows['EMPTY']['date_range'], {'first': None, 'last': None})
        self.assertEqual(rows['EMPTY']['file_count'], 0)

    def test_timeline_groups_utc_dates_and_counts_active_networks(self):
        response = assert_matches_contract(
            self, '/api/v1/stats/by-date/?interval=day&start_date=1986-01-01&end_date=1986-01-07',
            '/stats/by-date/', 200,
        )
        self.assertEqual(response.json()['data'], [
            {'date': '1986-01-01', 'observation_count': 2, 'networks_active': 2},
            {'date': '1986-01-07', 'observation_count': 1, 'networks_active': 1},
        ])
        week = self.client.get('/api/v1/stats/by-date', {'interval': 'week'}).json()
        self.assertEqual(week['data'], [
            {'date': '1985-12-30', 'observation_count': 3, 'networks_active': 2},
            {'date': '1986-01-06', 'observation_count': 1, 'networks_active': 1},
        ])
        month = self.client.get('/api/v1/stats/by-date/').json()
        self.assertEqual(month['interval'], 'month')
        self.assertEqual([row['date'] for row in month['data']], ['1985-12-01', '1986-01-01'])

    def test_invalid_timeline_filters_return_contract_errors(self):
        for query in (
            'interval=year', 'interval=', 'start_date=', 'end_date=19860101',
            'start_date=1986-02-30', 'start_date=1986-02-01&end_date=1986-01-01',
        ):
            with self.subTest(query=query):
                assert_matches_contract(self, f'/api/v1/stats/by-date/?{query}', '/stats/by-date/', 400)

    def test_empty_observation_data_has_null_dates_and_no_timeline(self):
        IdxMetaCommon.objects.all().delete()
        response = self.client.get('/api/v1/stats/summary')
        self.assertEqual(response.status_code, 200)
        summary = response.json()
        self.assertEqual(summary['total_observations'], 0)
        self.assertEqual(summary['date_range'], {'first': None, 'last': None})
        self.assertIsNone(summary['peak_observation_date'])
        self.assertEqual(self.client.get('/api/v1/stats/by-date/').json()['data'], [])

    def test_statistics_are_cached_and_query_parameters_do_not_share_results(self):
        response = self.client.get('/api/v1/stats/summary/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['total_files'], 3)
        self.assertEqual(self.client.get('/api/v1/stats/by-date/?interval=day').json()['interval'], 'day')
        self.assertEqual(self.client.get('/api/v1/stats/by-date/?interval=month').json()['interval'], 'month')
        IhwFiles.objects.create(
            filename='new.fit', subnet=self.first.subnet, type='FITS',
            arch_ver='1', digest='d' * 32, filesize=10,
        )
        self.assertEqual(self.client.get('/api/v1/stats/summary/').json()['total_files'], 3)
        cache.clear()
        self.assertEqual(self.client.get('/api/v1/stats/summary/').json()['total_files'], 4)

    def test_statistics_expire_after_24_hours(self):
        now = time.time()
        with patch('django.core.cache.backends.locmem.time') as clock:
            clock.time.return_value = now
            for path in ('summary', 'by-network', 'by-date'):
                response = self.client.get(f'/api/v1/stats/{path}/')
                self.assertEqual(response.status_code, 200)
                self.assertIn('max-age=86400', response['Cache-Control'])

            IhwFiles.objects.create(
                filename='new.fit', subnet=self.first.subnet, type='FITS',
                arch_ver='1', digest='d' * 32, filesize=10,
            )
            clock.time.return_value = now + 23 * 60 * 60
            self.assertEqual(self.client.get('/api/v1/stats/summary/').json()['total_files'], 3)
            clock.time.return_value = now + 24 * 60 * 60 + 1
            self.assertEqual(self.client.get('/api/v1/stats/summary/').json()['total_files'], 4)

    def test_statistics_support_etag_revalidation(self):
        response = self.client.get('/api/v1/stats/summary/', HTTP_HOST='localhost')

        self.assertEqual(response.status_code, 200)
        etag = response['ETag']
        self.assertIn('max-age=86400', response['Cache-Control'])

        cached = self.client.get(
            '/api/v1/stats/summary/',
            HTTP_HOST='localhost',
            HTTP_IF_NONE_MATCH=etag,
        )

        self.assertEqual(cached.status_code, 304)
        self.assertEqual(cached.content, b'')

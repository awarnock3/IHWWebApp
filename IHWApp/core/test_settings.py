"""Tests for settings helpers, production security settings, and the WSGI/ASGI entry points."""
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from IHWApp import settings as project_settings

PROJECT_DIR = str(Path(project_settings.__file__).resolve().parent.parent)


class EnvironmentHelperTests(SimpleTestCase):
    def test_env_bool(self):
        with patch.dict(os.environ, {'FLAG': ' Yes '}):
            self.assertTrue(project_settings.env_bool('FLAG'))
        for value in ('0', 'false', 'off', 'nope', ''):
            with patch.dict(os.environ, {'FLAG': value}):
                self.assertFalse(project_settings.env_bool('FLAG', default=True), value)
        with patch.dict(os.environ, clear=True):
            self.assertTrue(project_settings.env_bool('FLAG', default=True))
            self.assertFalse(project_settings.env_bool('FLAG'))

    def test_env_list_trims_and_drops_empty_items(self):
        with patch.dict(os.environ, {'HOSTS': ' a.example , ,b.example,'}):
            self.assertEqual(project_settings.env_list('HOSTS'), ['a.example', 'b.example'])
        with patch.dict(os.environ, clear=True):
            self.assertEqual(project_settings.env_list('HOSTS'), [])
            self.assertEqual(project_settings.env_list('HOSTS', default='x'), ['x'])

    def test_env_path_prefix_is_normalised(self):
        for value, expected in (('', ''), ('  ', ''), ('ihw', '/ihw'), ('/ihw/', '/ihw'), ('a/b', '/a/b')):
            with self.subTest(value=value), patch.dict(os.environ, {'PREFIX': value}):
                self.assertEqual(project_settings.env_path_prefix('PREFIX'), expected)


class EnvFileTests(SimpleTestCase):
    def load(self, text):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'app.env'
            path.write_text(text, encoding='utf-8')
            with patch.dict(os.environ, {'DJANGO_ENV_FILE': str(path), 'KEEP': 'original'}):
                project_settings.load_env_file()
                return dict(os.environ)

    def test_values_comments_quotes_and_existing_variables(self):
        environment = self.load(
            '# a comment\n\nPLAIN=value\nDOUBLE="quoted value"\nSINGLE=\'single\'\n'
            'NO_EQUALS_LINE\nKEEP=overridden\nEMPTY=\nEQ=a=b\n'
        )
        try:
            self.assertEqual(environment['PLAIN'], 'value')
            self.assertEqual(environment['DOUBLE'], 'quoted value')
            self.assertEqual(environment['SINGLE'], 'single')
            self.assertEqual(environment['EMPTY'], '')
            self.assertEqual(environment['EQ'], 'a=b')
            self.assertEqual(environment['KEEP'], 'original')
            self.assertNotIn('NO_EQUALS_LINE', environment)
        finally:
            for key in ('PLAIN', 'DOUBLE', 'SINGLE', 'EMPTY', 'EQ'):
                os.environ.pop(key, None)

    def test_missing_env_file_is_ignored(self):
        with patch.dict(os.environ, {'DJANGO_ENV_FILE': '/nonexistent/app.env'}):
            project_settings.load_env_file()


class ProductionSettingsTests(SimpleTestCase):
    def settings_for(self, **env):
        code = (
            'import sys, json; sys.path.insert(0, sys.argv[1]);'
            'import IHWApp.settings as s;'
            'print(json.dumps({k: getattr(s, k, None) for k in ('
            '"DEBUG", "SECURE_SSL_REDIRECT", "SECURE_HSTS_SECONDS", "SESSION_COOKIE_SECURE",'
            '"CSRF_COOKIE_SECURE", "X_FRAME_OPTIONS", "SECURE_CONTENT_TYPE_NOSNIFF",'
            '"SECURE_REFERRER_POLICY", "FORCE_SCRIPT_NAME")}))'
        )
        environment = {
            'PATH': os.environ.get('PATH', ''), 'DJANGO_TESTING': '1',
            'DJANGO_ENV_FILE': '/nonexistent/app.env', **env,
        }
        result = subprocess.run(
            [sys.executable, '-I', '-c', code, PROJECT_DIR],
            env=environment, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_production_defaults_are_hardened(self):
        values = self.settings_for(DJANGO_DEBUG='0')
        self.assertFalse(values['DEBUG'])
        self.assertTrue(values['SESSION_COOKIE_SECURE'])
        self.assertTrue(values['CSRF_COOKIE_SECURE'])
        self.assertEqual(values['X_FRAME_OPTIONS'], 'DENY')
        self.assertTrue(values['SECURE_CONTENT_TYPE_NOSNIFF'])
        self.assertEqual(values['SECURE_REFERRER_POLICY'], 'same-origin')
        self.assertFalse(values['SECURE_SSL_REDIRECT'])
        self.assertEqual(values['SECURE_HSTS_SECONDS'], 0)

    def test_production_security_settings_follow_the_environment(self):
        values = self.settings_for(
            DJANGO_DEBUG='0', DJANGO_SECURE_SSL_REDIRECT='1', DJANGO_SECURE_HSTS_SECONDS='3600',
            DJANGO_SECURE_COOKIES='0', DJANGO_FORCE_SCRIPT_NAME='ihw',
        )
        self.assertTrue(values['SECURE_SSL_REDIRECT'])
        self.assertEqual(values['SECURE_HSTS_SECONDS'], 3600)
        self.assertFalse(values['SESSION_COOKIE_SECURE'])
        self.assertEqual(values['FORCE_SCRIPT_NAME'], '/ihw')

    def test_debug_mode_leaves_production_hardening_off(self):
        values = self.settings_for(DJANGO_DEBUG='1')
        self.assertTrue(values['DEBUG'])
        self.assertIsNone(values['X_FRAME_OPTIONS'])


class EntryPointTests(SimpleTestCase):
    def test_wsgi_and_asgi_applications_load(self):
        for name in ('IHWApp.wsgi', 'IHWApp.asgi'):
            with self.subTest(module=name):
                module = importlib.import_module(name)
                self.assertTrue(callable(module.application))


class HalleyTrackerImportFallbackTests(SimpleTestCase):
    def test_missing_package_leaves_the_tag_unavailable(self):
        import core.templatetags.halley_tracker_embed as tag_module
        try:
            with patch.dict(sys.modules, {'halley_tracker.django_template_tags': None}):
                importlib.reload(tag_module)
                self.assertIsNone(tag_module.halley_tracker_html)
        finally:
            importlib.reload(tag_module)

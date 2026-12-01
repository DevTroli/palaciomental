import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from guardian_api.app import create_app


class AppTests(unittest.TestCase):
    def test_ping_does_not_require_django_or_database(self):
        with patch.dict(os.environ, {'GUARDIAO_SERVICE_TOKEN': 'test-only'}, clear=True):
            client = TestClient(create_app())
            response = client.get('/v1/ping')
            self.assertEqual((response.status_code, response.text), (200, 'pong'))
            self.assertEqual(client.get('/docs').status_code, 404)
            self.assertEqual(client.get('/openapi.json').status_code, 404)

    def test_refuses_insecure_production_configuration(self):
        env = {'GUARDIAO_SERVICE_TOKEN': 'test-only', 'GUARDIAO_LOCAL_HTTP': 'true',
               'RAILWAY_ENVIRONMENT_NAME': 'production'}
        with patch.dict(os.environ, env, clear=True), self.assertRaises(ValueError):
            create_app()

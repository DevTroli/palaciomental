import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from guardian_api.app import create_app
from guardian_api.diagnostics import routes


class DiagnosticsTests(unittest.TestCase):
    def test_failures_are_degraded_without_leaking_driver_errors(self):
        app = FastAPI()
        connect = Mock(side_effect=RuntimeError('secret-database-address'))
        app.include_router(routes(connect, AsyncMock(return_value={'status': 'indisponivel'})))
        response = TestClient(app).get('/v1/status')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'degradado')
        self.assertEqual(response.json()['dependencies']['database']['status'], 'indisponivel')
        self.assertNotIn('secret-database-address', response.text)

    def test_diagnostic_requires_authentication_before_database_access(self):
        monitor = Mock()
        with patch.dict(os.environ, {'GUARDIAO_SERVICE_TOKEN': 'test-only'}, clear=True):
            response = TestClient(create_app(monitoring=monitor)).get('/v1/status')
        self.assertEqual(response.status_code, 401)
        monitor.connect.assert_not_called()

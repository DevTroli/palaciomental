from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
import psycopg

from guardian_api.app import create_app
from guardian_api.public_status import current, history


class StatusTests(unittest.TestCase):
    def test_current_tenant_health_uses_each_latest_sample(self):
        now = datetime(2026, 12, 1, 12, 5, 30, tzinfo=timezone.utc)
        checks = [{'checked_at': now - timedelta(seconds=31), 'successful': False},
                  {'checked_at': now - timedelta(seconds=29), 'successful': True}]
        self.assertEqual(current(checks, now), 'falha')
        checks[0] = {'checked_at': now - timedelta(hours=1), 'successful': True}
        self.assertEqual(current(checks, now), 'sem_coleta')

    def test_history_preserves_failure_after_recovery_and_starts_on_first_check(self):
        now = datetime(2026, 12, 1, 12, 5, tzinfo=timezone.utc)
        first = now - timedelta(minutes=15)
        checks = [{'checked_at': first, 'successful': False}, {'checked_at': now, 'successful': True}]
        days = history(checks, first, now)
        self.assertEqual(len(days), 1)
        self.assertEqual(days[0]['estado'], 'falha')
        self.assertEqual(current([checks[-1]], now), 'funcionando')

    def test_page_survives_database_failure_without_claiming_health(self):
        monitor = Mock()
        monitor.connect.side_effect = psycopg.OperationalError('private-error-not-exposed')
        with patch.dict(os.environ, {'GUARDIAO_SERVICE_TOKEN': 'test-only', 'GUARDIAO_LOCAL_HTTP': 'true'}, clear=True):
            client = TestClient(create_app(monitoring=monitor))
            self.assertEqual(client.get('/status').status_code, 200)
            response = client.get('/v1/status/publico')
            self.assertEqual(response.json(), {'disponivel': False})
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertNotIn('private-error', response.text)

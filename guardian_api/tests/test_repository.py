"""Integração opt-in: somente banco descartável criado para esta suíte."""

import os
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch, AsyncMock, Mock
from uuid import uuid4

import psycopg

from guardian_api.repository import LinkRepository
from guardian_api.migrate import migrate, grant_runtime
from psycopg.rows import dict_row


@unittest.skipUnless(os.environ.get('GUARDIAN_TEST_POSTGRES') == '1', 'Requer PostgreSQL descartável')
class RepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = psycopg.connect(host='127.0.0.1', port=55447, dbname='postgres',
                                   user='postgres', password='disposable-test-only', autocommit=True)
        # Falha se o banco já existir: nunca reaproveitar ou limpar banco desconhecido.
        database, role = 'guardian_test_' + uuid4().hex, 'guardian_app_' + uuid4().hex
        cls.admin.execute(psycopg.sql.SQL('CREATE DATABASE {}').format(psycopg.sql.Identifier(database)))
        cls.admin.execute(psycopg.sql.SQL("CREATE ROLE {} LOGIN PASSWORD 'disposable-app-only'").format(psycopg.sql.Identifier(role)))
        with psycopg.connect(host='127.0.0.1', port=55447, dbname=database,
                             user='postgres', password='disposable-test-only', row_factory=dict_row) as conn:
            if migrate(conn) != 12 or migrate(conn) != 0:
                raise AssertionError('Release não idempotente')
            grant_runtime(conn, role)
        cls.env = patch.dict(os.environ, {
            'POSTGRES_HOST': '127.0.0.1', 'POSTGRES_PORT': '55447',
            'POSTGRES_DB': database, 'POSTGRES_USER': role,
            'POSTGRES_PASSWORD': 'disposable-app-only'})
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.admin.close()

    def test_queue_idempotency_revision_and_runtime_privileges(self):
        repository = LinkRepository()
        original = [{'link_id': 1, 'url': 'https://example.org'}]
        repository.enqueue(original)
        repository.enqueue(original)
        with repository.connect() as conn:
            self.assertEqual(conn.execute('SELECT url_revision FROM guardiao.link_check WHERE link_id=1').fetchone()['url_revision'], 1)
            conn.execute("UPDATE guardiao.link_check SET status='ACESSIVEL', checked_at=now() WHERE link_id=1")
        repository.enqueue(original)
        self.assertEqual(repository.results([1])[0]['status'], 'ACESSIVEL')
        repository.enqueue([{'link_id': 1, 'url': 'https://example.org/new'}])
        self.assertEqual(repository.results([1])[0]['status'], None)
        with repository.connect() as conn:
            self.assertEqual(conn.execute('SELECT url_revision FROM guardiao.link_check WHERE link_id=1').fetchone()['url_revision'], 2)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                conn.execute('CREATE TABLE guardiao.not_allowed(id integer)')
        with repository.connect() as conn:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                conn.execute('DELETE FROM guardiao.flyway_schema_history')
        repository.delete(1)
        repository.delete(1)
        self.assertEqual(repository.results([1]), [])

    def test_failed_batch_rolls_back_all_rows(self):
        repository = LinkRepository()
        with self.assertRaises(psycopg.errors.CheckViolation):
            repository.enqueue([{'link_id': 50, 'url': 'https://example.org'},
                                {'link_id': -1, 'url': 'https://example.org'}])
        self.assertEqual(repository.results([50]), [])

    def test_exclusive_claim_expiry_and_revision(self):
        repository = LinkRepository()
        repository.enqueue([{'link_id': 70, 'url': 'https://example.org'}])
        now = datetime.now(timezone.utc)
        claim = repository.claim(uuid4(), now, now + timedelta(minutes=2))
        self.assertEqual(claim['link_id'], 70)
        self.assertIsNone(repository.claim(uuid4(), now, now + timedelta(minutes=2)))
        repository.enqueue([{'link_id': 70, 'url': 'https://example.org/changed'}])
        self.assertFalse(repository.complete(claim, 'ACESSIVEL', now, now + timedelta(hours=72)))
        claim = repository.claim(uuid4(), now + timedelta(seconds=1), now + timedelta(minutes=2))
        expired = now + timedelta(minutes=3)
        self.assertFalse(repository.complete(claim, 'ACESSIVEL', expired, expired + timedelta(hours=72)))
        replacement = repository.claim(uuid4(), expired, expired + timedelta(minutes=2))
        self.assertIsNotNone(replacement)
        self.assertTrue(repository.complete(replacement, 'QUEBRADO', expired, expired + timedelta(hours=72)))
        self.assertFalse(repository.complete(replacement, 'QUEBRADO', expired, expired + timedelta(hours=72)))
        self.assertEqual(repository.results([70])[0]['failed_cycles'], 1)
        repository.delete(70)

    def test_domain_lease_excludes_other_workers(self):
        repository = LinkRepository()
        first, second = uuid4(), uuid4()
        until = datetime.now(timezone.utc) + timedelta(minutes=2)
        self.assertTrue(repository.acquire_domain('example.org', first, until))
        self.assertFalse(repository.acquire_domain('example.org', second, until))
        repository.release_domain('example.org', second)
        self.assertFalse(repository.acquire_domain('example.org', second, until))
        repository.release_domain('example.org', first)
        self.assertTrue(repository.acquire_domain('example.org', second, until))
        repository.release_domain('example.org', second)

    def test_incident_thresholds_and_recovery(self):
        from guardian_api.monitoring import Monitoring
        monitor = Monitoring()
        start = datetime.now(timezone.utc) - timedelta(hours=2)
        with monitor.connect() as conn:
            for minute in (0, 15, 30, 45, 60):
                monitor.record(conn, 'inicio', False, start + timedelta(minutes=minute))
            types = {row['event_type'] for row in conn.execute('SELECT event_type FROM guardiao.incident_alert_events')}
            self.assertEqual(types, {'opened', 'public'})
            monitor.record(conn, 'inicio', False, start + timedelta(minutes=75))
            types = {row['event_type'] for row in conn.execute('SELECT event_type FROM guardiao.incident_alert_events')}
            self.assertEqual(types, {'opened', 'public', 'severe', 'extended'})
            monitor.record(conn, 'inicio', True, start + timedelta(minutes=90))
            self.assertIsNone(conn.execute("SELECT recovered_at FROM guardiao.service_incidents WHERE journey='inicio'").fetchone()['recovered_at'])
            monitor.record(conn, 'inicio', True, start + timedelta(minutes=105))
            self.assertIsNotNone(conn.execute("SELECT recovered_at FROM guardiao.service_incidents WHERE journey='inicio'").fetchone()['recovered_at'])
            # A repetição do mesmo ciclo não cria novas coletas nem eventos.
            monitor.record(conn, 'inicio', True, start + timedelta(minutes=105))
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM guardiao.service_checks WHERE journey='inicio'").fetchone()['n'], 8)

    def test_alert_retry_and_email_fallback_are_persisted(self):
        from guardian_api.alerts import process
        from guardian_api.monitoring import Monitoring, event
        monitor = Monitoring()
        with monitor.connect() as conn:
            incident = conn.execute("INSERT INTO guardiao.service_incidents(journey,started_at) VALUES ('test-alert',now()) RETURNING id").fetchone()['id']
            event(conn, incident, 'opened', datetime.now(timezone.utc))
            event_id = conn.execute('SELECT id FROM guardiao.incident_alert_events WHERE incident_id=%s', (incident,)).fetchone()['id']
        sender = Mock(send=AsyncMock(return_value='RETRY'))
        for attempt in range(3):
            process('discord', monitor, sender)
            with monitor.connect() as conn:
                row = conn.execute("SELECT * FROM guardiao.incident_alert_deliveries WHERE event_id=%s AND channel='discord'", (event_id,)).fetchone()
                self.assertEqual(row['attempts'], attempt + 1)
                self.assertEqual(row['status'], 'failed' if attempt == 2 else 'pending')
                conn.execute("UPDATE guardiao.incident_alert_deliveries SET next_attempt_at=now() WHERE event_id=%s", (event_id,))
        with monitor.connect() as conn:
            self.assertEqual(conn.execute("SELECT status FROM guardiao.incident_alert_deliveries WHERE event_id=%s AND channel='email'", (event_id,)).fetchone()['status'], 'pending')
            conn.execute('DELETE FROM guardiao.incident_alert_deliveries WHERE event_id=%s', (event_id,))
            conn.execute('DELETE FROM guardiao.incident_alert_events WHERE id=%s', (event_id,))
            conn.execute('DELETE FROM guardiao.service_incidents WHERE id=%s', (incident,))

    def test_tenant_snapshot_and_public_isolation(self):
        from fastapi.testclient import TestClient
        from guardian_api.app import create_app
        values = [{'organizationId': str(uuid4()), 'hostname': f'tenant{i}.example.org',
                   'slug': f'tenant-{i}', 'displayName': f'Organização {i}'} for i in range(700)]
        with patch.dict(os.environ, {'GUARDIAO_SERVICE_TOKEN': 'test-only', 'GUARDIAO_LOCAL_HTTP': 'true'}):
            client = TestClient(create_app(), headers={'Authorization': 'Bearer test-only'})
            self.assertEqual(client.put('/v1/guardiao/tenants', json={'tenants': values}).status_code, 204)
            invalid = [values[0], values[0]]
            self.assertEqual(client.put('/v1/guardiao/tenants', json={'tenants': invalid}).status_code, 400)
            response = client.get('/v1/status/org/tenant-0')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['organizacao'], 'Organização 0')
            self.assertNotIn('Organização 1', response.text)
            self.assertEqual(client.get('/v1/status/org/not-found').status_code, 404)
            self.assertEqual(client.get('/v1/status/publico').status_code, 200)
            self.assertEqual(client.put('/v1/guardiao/tenants', json={'tenants': []}).status_code, 204)

    def test_monitoring_incident_reaches_tenant_status_and_inbox(self):
        from fastapi.testclient import TestClient
        from guardian_api.app import create_app
        from guardian_api.monitoring import Monitoring
        monitor = Monitoring()
        organization = str(uuid4())
        key = 'organizacao:' + organization
        start = datetime.now(timezone.utc) - timedelta(minutes=80)
        env = {'GUARDIAO_SERVICE_TOKEN': 'test-only', 'GUARDIAO_LOCAL_HTTP': 'true',
               'STATUS_MONITOR_ENABLED': 'true'}
        with patch.dict(os.environ, env):
            client = TestClient(create_app(), headers={'Authorization': 'Bearer test-only'})
            self.assertEqual(client.put('/v1/guardiao/tenants', json={'tenants': [{
                'organizationId': organization, 'hostname': 'incident.example.org',
                'slug': 'incident-test', 'displayName': 'Turma de teste'}]}).status_code, 204)
            with monitor.connect() as conn:
                for minute in (0, 15, 30, 45, 60, 75):
                    monitor.record(conn, key, False, start + timedelta(minutes=minute))
            public = client.get('/v1/status/org/incident-test').json()
            self.assertEqual(public['jornadas'][0]['estado'], 'falha')
            self.assertTrue(public['incidentes'])
            alerts = client.get('/v1/guardiao/alertas/inbox').json()
            alert = next(item for item in alerts if item['tenantHost'] == 'incident.example.org')
            self.assertEqual(alert['journey'], 'organizacao')
            path = f"/v1/guardiao/alertas/inbox/{alert['id']}/rejeitar"
            self.assertEqual(client.post(path).status_code, 204)
            self.assertEqual(client.post(path).status_code, 204)
            remaining = client.get('/v1/guardiao/alertas/inbox').json()
            self.assertNotIn(alert['id'], [item['id'] for item in remaining])
            with monitor.connect() as conn:
                delivery = conn.execute("SELECT status,last_error FROM guardiao.incident_alert_deliveries WHERE event_id=%s AND channel='inbox'", (alert['id'],)).fetchone()
                self.assertEqual(delivery, {'status': 'failed', 'last_error': 'TENANT_NOT_FOUND'})
                # Limpa somente os dados criados por este cenário.
                conn.execute('DELETE FROM guardiao.incident_alert_events WHERE incident_id IN (SELECT id FROM guardiao.service_incidents WHERE journey=%s)', (key,))
                conn.execute('DELETE FROM guardiao.service_incidents WHERE journey=%s', (key,))
                conn.execute('DELETE FROM guardiao.service_checks WHERE journey=%s', (key,))
                conn.execute('DELETE FROM guardiao.service_journeys WHERE journey=%s', (key,))
                conn.execute('DELETE FROM guardiao.monitored_tenants WHERE organization_id=%s', (organization,))

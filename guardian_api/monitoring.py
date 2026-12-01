"""Coletas e transições persistidas sem importar Django."""

import asyncio
from datetime import datetime, timedelta, timezone
import os
from uuid import UUID

import aiohttp

from guardian_api.probe import DestinationPolicy, PinnedResolver
from guardian_api.repository import LinkRepository

NAMES = {'inicio': 'Página inicial', 'vitrine': 'Vitrine de projetos', 'entrada': 'Entrada',
         'cadastro': 'Cadastro', 'organizacao': 'Entrada da organização',
         'login': 'Login de membro', 'projetos': 'Consulta de projetos',
         'programas_e_turmas': 'Consulta de programas e turmas'}


def enabled():
    production = os.environ.get('RAILWAY_ENVIRONMENT_NAME') == 'production' or bool(
        set(os.environ.get('SPRING_PROFILES_ACTIVE', '').split(',')) & {'prod', 'production'})
    return production and os.environ.get('STATUS_MONITOR_ENABLED', 'false').lower() == 'true'


def event(connection, incident_id, kind, now):
    created = connection.execute('''INSERT INTO guardiao.incident_alert_events
        (incident_id, event_type, created_at) VALUES (%s, %s, %s)
        ON CONFLICT (incident_id, event_type) DO NOTHING RETURNING id''', (incident_id, kind, now)).fetchone()
    if not created or kind == 'public':
        return
    channels = ['inbox'] if kind == 'severe' else ['discord', 'email'] if kind == 'extended' else ['discord']
    for channel in channels:
        if channel == 'email':
            email_fallback(connection, created['id'], now)
        else:
            connection.execute('''INSERT INTO guardiao.incident_alert_deliveries
                (event_id, channel, next_attempt_at) VALUES (%s, %s, %s)''', (created['id'], channel, now))


def email_fallback(connection, event_id, now):
    incident = connection.execute('SELECT incident_id FROM guardiao.incident_alert_events WHERE id=%s', (event_id,)).fetchone()
    connection.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f"alert-email:{incident['incident_id']}",))
    connection.execute('''INSERT INTO guardiao.incident_alert_deliveries(event_id, channel, next_attempt_at)
        SELECT e.id, 'email', %s FROM guardiao.incident_alert_events e WHERE e.id=%s
        AND (e.event_type='recovered' OR NOT EXISTS (
          SELECT 1 FROM guardiao.incident_alert_deliveries d
          JOIN guardiao.incident_alert_events other ON other.id=d.event_id
          WHERE other.incident_id=e.incident_id AND other.event_type IN ('opened','extended')
          AND d.channel='email' AND d.status IN ('pending','sent')))
        ON CONFLICT (event_id, channel) DO NOTHING''', (now, event_id))


class Monitoring:
    def __init__(self, connect=None):
        self.connect = connect or LinkRepository().connect

    def tenant_host(self, connection, journey):
        if journey.startswith(('organizacao:', 'sondagem:')):
            organization = UUID(journey.split(':')[1])
            row = connection.execute('SELECT hostname FROM guardiao.monitored_tenants WHERE organization_id=%s',
                                     (organization,)).fetchone()
            return row['hostname'] if row else None
        return None

    def record(self, connection, journey, success, now):
        connection.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('status:' + journey,))
        previous = connection.execute('''SELECT successful, checked_at FROM guardiao.service_checks
            WHERE journey=%s ORDER BY checked_at DESC LIMIT 1''', (journey,)).fetchone()
        if previous and previous['checked_at'] > now - timedelta(seconds=240):
            return
        connection.execute('''INSERT INTO guardiao.service_journeys(journey, started_at) VALUES (%s,%s)
            ON CONFLICT (journey) DO NOTHING''', (journey, now))
        connection.execute('INSERT INTO guardiao.service_checks VALUES (%s,%s,%s)', (journey, now, success))
        if previous and previous['successful'] == success and previous['checked_at'] > now - timedelta(minutes=30):
            if success:
                rows = connection.execute('''UPDATE guardiao.service_incidents SET recovered_at=%s
                    WHERE journey=%s AND recovered_at IS NULL RETURNING id''', (now, journey)).fetchall()
            else:
                rows = connection.execute('''INSERT INTO guardiao.service_incidents(journey,started_at,tenant_host)
                    VALUES (%s,%s,%s) ON CONFLICT (journey) WHERE recovered_at IS NULL
                    DO NOTHING RETURNING id''', (journey, previous['checked_at'], self.tenant_host(connection, journey))).fetchall()
            for row in rows:
                event(connection, row['id'], 'recovered' if success else 'opened', now)
        if not success:
            self.escalate(connection, journey, now)
        connection.execute('DELETE FROM guardiao.service_checks WHERE checked_at < %s', (now - timedelta(days=31),))

    def escalate(self, connection, journey, now):
        incident = connection.execute('''SELECT id FROM guardiao.service_incidents
            WHERE journey=%s AND recovered_at IS NULL''', (journey,)).fetchone()
        if not incident:
            return
        checks = connection.execute('''SELECT successful, checked_at FROM guardiao.service_checks
            WHERE journey=%s ORDER BY checked_at DESC LIMIT 20''', (journey,)).fetchall()
        start = newer = now
        for check in checks:
            if check['successful'] or newer - check['checked_at'] >= timedelta(minutes=30):
                break
            start = newer = check['checked_at']
        if now - start >= timedelta(minutes=15):
            event(connection, incident['id'], 'public', now)
        if now - start > timedelta(hours=1):
            event(connection, incident['id'], 'severe', now)
            event(connection, incident['id'], 'extended', now)

    def save(self, journey, success):
        with self.connect() as connection:
            self.record(connection, journey, success, datetime.now(timezone.utc))

    def tenants(self):
        with self.connect() as connection:
            return connection.execute('''SELECT organization_id, hostname FROM guardiao.monitored_tenants
                WHERE synced_at >= now() - interval '10 minutes' ORDER BY organization_id''').fetchall()

    async def collect(self):
        base = os.environ.get('DJANGO_APP_URL', '').rstrip('/')
        for key, path in [('inicio', ''), ('vitrine', '/projetos/'), ('entrada', '/entrar/'), ('cadastro', '/cadastrar/')]:
            if base.startswith('https://'):
                success = await page_probe(base + path, f'data-status-probe="{key}"')
                await asyncio.to_thread(self.save, key, success)
        for tenant in await asyncio.to_thread(self.tenants):
            success = await page_probe('https://' + tenant['hostname'] + '/entrar/', 'data-status-probe="organizacao"')
            await asyncio.to_thread(self.save, 'organizacao:' + str(tenant['organization_id']), success)


async def page_probe(url, marker):
    try:
        host, addresses = await DestinationPolicy().validate(url)
        connector = aiohttp.TCPConnector(resolver=PinnedResolver(host, addresses), limit=1, use_dns_cache=False)
        async with aiohttp.ClientSession(connector=connector, timeout=aiohttp.ClientTimeout(total=12, connect=4),
                                         trust_env=False, cookie_jar=aiohttp.DummyCookieJar()) as session:
            async with session.get(url, allow_redirects=False) as response:
                if response.status != 200:
                    return False
                content = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    content.extend(chunk[:262144 - len(content)])
                    if len(content) >= 262144:
                        break
                return marker.encode() in content
    except Exception:
        return False

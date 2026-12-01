"""Estado atual e histórico diário, consultados diretamente no PostgreSQL."""

from datetime import datetime, time, timedelta, timezone
import os
import re
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
import psycopg

from guardian_api.monitoring import NAMES, enabled

ZONE = ZoneInfo('America/Sao_Paulo')
PROBES = ('login', 'projetos', 'programas_e_turmas')


def current(checks, now):
    fresh = now - timedelta(minutes=30)
    if any(row['checked_at'] is not None and row['checked_at'] >= fresh and not row['successful'] for row in checks):
        return 'falha'
    if not checks or any(row['checked_at'] is None or row['checked_at'] < fresh for row in checks):
        return 'sem_coleta'
    return 'funcionando'


def history(checks, first, now):
    if first is None:
        return []
    today = now.astimezone(ZONE).date()
    date = max(first.astimezone(ZONE).date(), today - timedelta(days=29))
    result = []
    while date <= today:
        beginning = max(datetime.combine(date, time.min, ZONE), first)
        end = datetime.combine(date + timedelta(days=1), time.min, ZONE)
        today_open = now < end
        if today_open:
            end = now
        expected = max(1, int(((end - beginning).total_seconds() + (0 if today_open else -1)) // 900) + 1)
        rows = [row for row in checks if row['checked_at'].astimezone(ZONE).date() == date]
        state = ('sem_coleta' if not rows else 'falha' if any(not row['successful'] for row in rows)
                 else 'parcial' if len(rows) < expected else 'funcionando')
        result.append({'data': date.isoformat(), 'coletas': len(rows), 'esperadas': expected, 'estado': state})
        date += timedelta(days=1)
    return result


def journey_name(key):
    if key.startswith('organizacao:'):
        key = 'organizacao'
    elif key.startswith('sondagem:'):
        key = key.rsplit(':', 1)[-1]
    return NAMES.get(key, 'Serviço')


def journey(connection, key, name, start, now, required=True):
    checks = connection.execute('''SELECT max(checked_at) AS checked_at, bool_and(successful) AS successful
        FROM guardiao.service_checks WHERE (journey=%s OR (%s='organizacao' AND journey LIKE 'organizacao:%%'))
        AND checked_at >= %s GROUP BY date_bin(interval '15 minutes',checked_at,timestamptz '2000-01-01')
        ORDER BY max(checked_at) DESC''', (key, key, start)).fetchall()
    first = connection.execute('''SELECT min(started_at) AS first FROM guardiao.service_journeys
        WHERE journey=%s OR (%s='organizacao' AND journey LIKE 'organizacao:%%')''', (key, key)).fetchone()['first']
    if first is None and checks:
        first = checks[-1]['checked_at']
    if first is None and not required:
        return None
    if key == 'organizacao':
        latest = connection.execute('''SELECT c.checked_at,c.successful FROM guardiao.monitored_tenants t
            LEFT JOIN LATERAL (SELECT checked_at,successful FROM guardiao.service_checks
              WHERE journey='organizacao:' || t.organization_id::text ORDER BY checked_at DESC LIMIT 1) c ON true
            WHERE t.synced_at >= now() - interval '10 minutes' ''').fetchall()
    else:
        latest = connection.execute('''SELECT checked_at,successful FROM guardiao.service_checks
            WHERE journey=%s ORDER BY checked_at DESC LIMIT 1''', (key,)).fetchall()
    last_at = max((row['checked_at'] for row in latest if row['checked_at']), default=None)
    return {'nome': name, 'estado': current(latest, now), 'ultima_verificacao': last_at.isoformat() if last_at else '',
            'dias': history(checks, first, now)}


def payload(connection, slug=None):
    now = datetime.now(timezone.utc)
    start = datetime.combine(now.astimezone(ZONE).date() - timedelta(days=29), time.min, ZONE)
    result = {'disponivel': True}
    organization = None
    if slug is not None:
        organization = connection.execute('''SELECT * FROM guardiao.monitored_tenants
            WHERE slug=%s AND display_name IS NOT NULL AND synced_at >= now() - interval '10 minutes' ''', (slug,)).fetchone()
        if organization is None:
            return None
        org_id = str(organization['organization_id'])
        keys = [('organizacao:' + org_id, 'Página de entrada', True),
                *[(f'sondagem:{org_id}:{key}', NAMES[key], False) for key in PROBES]]
        result.update(organizacao=organization['display_name'], slug=slug,
                      cores={'principal': organization['primary_color'] or '', 'destaque': organization['accent_color'] or ''})
    else:
        keys = [(key, NAMES[key], True) for key in ('inicio', 'vitrine', 'entrada', 'cadastro', 'organizacao')]
    result['jornadas'] = [row for key, name, required in keys
                          if (row := journey(connection, key, name, start, now, required)) is not None]
    condition = ''
    params = [start, start]
    if organization:
        condition = ' AND (i.journey=%s OR i.journey LIKE %s)'
        params += ['organizacao:' + org_id, 'sondagem:' + org_id + ':%']
    incidents = connection.execute('''SELECT i.journey,i.started_at,i.recovered_at FROM guardiao.service_incidents i
        WHERE i.retired_at IS NULL AND EXISTS (SELECT 1 FROM guardiao.incident_alert_events e
          WHERE e.incident_id=i.id AND e.event_type='public')
        AND (i.started_at >= %s OR i.recovered_at IS NULL OR i.recovered_at >= %s)'''
        + condition + ' ORDER BY i.started_at DESC LIMIT 100', params).fetchall()
    result['incidentes'] = [{'jornada': journey_name(row['journey']), 'inicio': row['started_at'].isoformat(),
                            'fim': row['recovered_at'].isoformat() if row['recovered_at'] else ''} for row in incidents]
    return result


def routes(monitor):
    router = APIRouter()

    def response(slug=None):
        preview = os.environ.get('GUARDIAO_LOCAL_HTTP', 'false').lower() == 'true'
        body = {'disponivel': False}
        if enabled() or preview:
            try:
                with monitor.connect() as connection:
                    body = payload(connection, slug)
            except (psycopg.Error, KeyError):
                body = {'disponivel': False}
        return JSONResponse(body, status_code=404 if body is None else 200, headers={'Cache-Control': 'no-store'})

    @router.get('/v1/status/publico', include_in_schema=False)
    @router.get('/v1/status-publico', include_in_schema=False)
    def global_status():
        return response()

    @router.get('/v1/status/org/{slug}', include_in_schema=False)
    def tenant_status(slug: str):
        if len(slug) > 80 or not re.fullmatch('[A-Za-z0-9_-]+', slug):
            return Response(status_code=404)
        return response(slug)

    return router

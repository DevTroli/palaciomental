"""Diagnóstico autenticado consumido pelo Django."""

import asyncio
from datetime import datetime, timezone
import os
import time

import aiohttp
from fastapi import APIRouter


def database_status(connect):
    start = time.monotonic()
    try:
        with connect() as connection:
            details = connection.execute('''SELECT version() AS version,
                (SELECT setting FROM pg_settings WHERE name='max_connections') AS max_connections,
                (SELECT count(*) FROM pg_stat_activity) AS used_connections''').fetchone()
        result = {'status': 'operacional', 'details': details}
    except Exception:
        result = {'status': 'indisponivel'}
    return {**result, 'response_time_ms': int((time.monotonic() - start) * 1000)}


async def django_status():
    start = time.monotonic()
    result = {'status': 'indisponivel'}
    try:
        target = os.environ.get('DJANGO_APP_URL', 'http://django:8000').rstrip('/') + '/pronto'
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3), trust_env=False) as session:
            async with session.get(target, allow_redirects=False) as response:
                result = {'status': 'operacional' if 200 <= response.status < 300 else 'degradado'}
                # O diagnóstico não precisa copiar dados arbitrários do serviço remoto.
    except (aiohttp.ClientError, OSError, TimeoutError, ValueError):
        pass
    return {**result, 'response_time_ms': int((time.monotonic() - start) * 1000)}


def routes(connect, probe=django_status):
    router = APIRouter()

    @router.get('/v1/status')
    async def status():
        database, django = await asyncio.gather(asyncio.to_thread(database_status, connect), probe())
        fields = {'commit': 'RAILWAY_GIT_COMMIT_SHA', 'author': 'RAILWAY_GIT_AUTHOR',
                  'branch': 'RAILWAY_GIT_BRANCH', 'service': 'RAILWAY_SERVICE_NAME',
                  'environment': 'RAILWAY_ENVIRONMENT_NAME'}
        return {'service': 'palacio-mental-status', 'checked_at': datetime.now(timezone.utc).isoformat(),
                'status': 'operacional' if all(item['status'] == 'operacional' for item in (database, django)) else 'degradado',
                'deployment': {key: os.environ[value] for key, value in fields.items() if os.environ.get(value)},
                'dependencies': {'database': database, 'django_app': django}}

    return router

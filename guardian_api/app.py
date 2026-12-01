"""Base HTTP da migração. Ainda não substitui o serviço atual."""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, Response, FileResponse
from fastapi.exceptions import RequestValidationError
import psycopg

from guardian_api.security import ServiceAuth
from guardian_api.links import routes
from guardian_api.repository import LinkRepository
from guardian_api.threats import ThreatService
from guardian_api.monitoring import Monitoring
from guardian_api import tenants, inbox, public_status


def create_app(repository=None, threats=None, monitoring=None):
    secret = os.environ.get('GUARDIAO_SERVICE_TOKEN', '')
    local_http = os.environ.get('GUARDIAO_LOCAL_HTTP', 'false').lower() == 'true'
    production = os.environ.get('RAILWAY_ENVIRONMENT_NAME', '').lower() == 'production'
    profiles = set(os.environ.get('SPRING_PROFILES_ACTIVE', '').split(','))
    if local_http and (production or profiles.intersection({'production', 'prod'})):
        raise ValueError('HTTP local não permitido em produção')
    # Validação imediata, sem aguardar a primeira requisição.
    ServiceAuth(None, secret=secret, local_http=local_http)
    docs = os.environ.get('SWAGGER_ENABLED', 'false').lower() == 'true'
    app = FastAPI(title='Guardião de Contexto', version='1.0',
                  docs_url='/docs' if docs else None, redoc_url=None,
                  openapi_url='/openapi.json' if docs else None)
    app.add_middleware(ServiceAuth, secret=secret, local_http=local_http)
    app.include_router(routes(repository if repository is not None else LinkRepository(),
                              threats if threats is not None else ThreatService(
                                  os.environ.get('GUARDIAO_SAFE_BROWSING_KEY', ''))))
    monitor = monitoring if monitoring is not None else Monitoring()
    app.include_router(tenants.routes(monitor))
    app.include_router(inbox.routes(monitor))
    app.include_router(public_status.routes(monitor))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        # Não devolver URLs privadas ou conteúdo recebido em erros de validação.
        return Response(status_code=400)

    @app.exception_handler(psycopg.Error)
    async def database_unavailable(request, error):
        return Response(status_code=503)

    static = Path(__file__).parent / 'static'

    @app.get('/', include_in_schema=False)
    @app.get('/status', include_in_schema=False)
    @app.get('/status/org/{slug}', include_in_schema=False)
    async def status_page():
        return FileResponse(static / 'index.html', media_type='text/html')

    @app.get('/favicon.ico', include_in_schema=False)
    async def favicon():
        return FileResponse(static / 'favicon.ico')

    @app.get('/palacio-logo.png', include_in_schema=False)
    async def logo():
        return FileResponse(static / 'palacio-logo.png')

    @app.get('/v1/ping', response_class=PlainTextResponse)
    async def ping():
        return 'pong'

    return app

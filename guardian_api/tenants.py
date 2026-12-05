"""Snapshot institucional atômico e sondagens autorizadas."""

import re
from datetime import datetime, timezone
from uuid import UUID
from urllib.parse import urlsplit

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, StrictBool, field_validator

from guardian_api.monitoring import enabled


class Tenant(BaseModel):
    organizationId: UUID
    hostname: str = Field(max_length=253, pattern=r'^[a-z0-9-]+(?:\.[a-z0-9-]+)+$')
    slug: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9_-]+$')
    displayName: str | None = Field(default=None, max_length=160)
    primaryColor: str | None = None
    accentColor: str | None = None

    @field_validator('displayName')
    @classmethod
    def name(cls, value):
        if value is not None and not value.strip():
            raise ValueError('Nome vazio')
        return value

    @field_validator('primaryColor', 'accentColor')
    @classmethod
    def color(cls, value):
        return value if value and re.fullmatch(r'#[0-9a-fA-F]{6}', value) else None


class Snapshot(BaseModel):
    tenants: list[Tenant] = Field(max_length=1000)

    @field_validator('tenants')
    @classmethod
    def unique(cls, tenants):
        for field in ('organizationId', 'hostname', 'slug'):
            values = [getattr(item, field) for item in tenants if getattr(item, field) is not None]
            if len(values) != len(set(values)):
                raise ValueError('Organização repetida')
        return tenants


class ProbeResult(BaseModel):
    origin: str
    login: StrictBool
    projetos: StrictBool
    programas_e_turmas: StrictBool

    @field_validator('origin')
    @classmethod
    def valid_origin(cls, value):
        uri = urlsplit(value)
        host = uri.hostname or ''
        if (not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+', host)
                or value != 'https://' + host):
            raise ValueError('Informe somente a origem HTTPS do domínio cadastrado')
        return value


def routes(monitor):
    router = APIRouter(prefix='/v1/guardiao')

    @router.put('/tenants')
    def synchronize(snapshot: Snapshot):
        with monitor.connect() as connection:
            connection.execute('LOCK TABLE guardiao.monitored_tenants IN EXCLUSIVE MODE')
            connection.execute('DELETE FROM guardiao.monitored_tenants')
            with connection.cursor() as cursor:
                cursor.executemany('''INSERT INTO guardiao.monitored_tenants
                    (organization_id,hostname,slug,display_name,primary_color,accent_color)
                    VALUES (%(organizationId)s,%(hostname)s,%(slug)s,%(displayName)s,%(primaryColor)s,%(accentColor)s)''',
                                   [item.model_dump() for item in snapshot.tenants])
        return Response(status_code=204)

    @router.post('/sondagens', include_in_schema=False)
    def publish(result: ProbeResult):
        if not enabled():
            return Response(status_code=404)
        if not result.login and (result.projetos or result.programas_e_turmas):
            return Response(status_code=400)
        host = urlsplit(result.origin).hostname
        with monitor.connect() as connection:
            row = connection.execute('''SELECT organization_id FROM guardiao.monitored_tenants
                WHERE hostname=%s AND synced_at >= now() - interval '10 minutes' ''', (host,)).fetchone()
            if not row:
                return Response(status_code=404)
            for key in ('login', 'projetos', 'programas_e_turmas'):
                if key == 'login' or result.login:
                    monitor.record(connection, f"sondagem:{row['organization_id']}:{key}",
                                   getattr(result, key), datetime.now(timezone.utc))
        return Response(status_code=204)

    return router

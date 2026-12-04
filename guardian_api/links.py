"""Contrato HTTP compatível com os consumidores Django."""

from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, StrictInt, field_validator


class Link(BaseModel):
    link_id: StrictInt = Field(gt=0, le=9223372036854775807)
    url: str = Field(min_length=1, max_length=500)

    @field_validator('url')
    @classmethod
    def valid_url(cls, value):
        parsed = urlsplit(value)
        if (parsed.scheme.lower() not in {'http', 'https'} or not parsed.hostname
                or len(parsed.hostname) > 253 or parsed.username is not None
                or any(c.isspace() or ord(c) < 32 for c in value)):
            raise ValueError('URL inválida')
        value = quote(value, safe=":/?#[]@!$&'()*+,;=%")
        if len(value) > 500:
            raise ValueError('URL excede o limite')
        return value


class Batch(BaseModel):
    links: list[Link] = Field(min_length=1, max_length=100)

    @field_validator('links')
    @classmethod
    def unique_ids(cls, links):
        if len({link.link_id for link in links}) != len(links):
            raise ValueError('IDs repetidos')
        return links


class ResultRequest(BaseModel):
    link_ids: list[StrictInt] = Field(max_length=100)

    @field_validator('link_ids')
    @classmethod
    def positive_ids(cls, ids):
        if any(value <= 0 or value > 9223372036854775807 for value in ids):
            raise ValueError('ID inválido')
        return ids


class ThreatRequest(BaseModel):
    urls: list[str] = Field(max_length=6)

    @field_validator('urls')
    @classmethod
    def limited_urls(cls, urls):
        if any(len(url) > 500 for url in urls):
            raise ValueError('URL excede o limite')
        return urls


def routes(repository, threats):
    router = APIRouter(prefix='/v1/guardiao/links', tags=['Links'])

    @router.post('', status_code=202, summary='Agendar verificação', description='Recebe até 100 links. Links novos entram na fila imediatamente; URLs inalteradas preservam o resultado.')
    def submit(body: Batch):
        repository.enqueue([item.model_dump() for item in body.links])
        return Response(status_code=202)

    @router.post('/results', summary='Consultar resultados', description='Consulta até 100 IDs autorizados pelo Django. A primeira verificação pode estar pendente.')
    def results(body: ResultRequest):
        return repository.results(body.link_ids)

    @router.post('/threats', summary='Consultar ameaças', description='Avalia até seis URLs por prefixos de hash. Sem provedor disponível, retorna UNVERIFIED.')
    async def check_threats(body: ThreatRequest):
        return [await threats.check(url) for url in body.urls]

    @router.delete('/{link_id}', status_code=204, summary='Remover link da verificação')
    def delete(link_id: int):
        if not 0 < link_id <= 9223372036854775807:
            return Response(status_code=400)
        repository.delete(link_id)
        return Response(status_code=204)

    return router

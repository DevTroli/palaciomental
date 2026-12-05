"""Reputação por prefixos, com cache limitado e validade preservada."""

import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hmac
import re

import aiohttp

from guardian_api.threat_hashes import candidates
from guardian_api.threat_protocol import decode_response


def unverified():
    return {'state': 'UNVERIFIED', 'checkedAt': None, 'expiresAt': None}


class GoogleTransport:
    def __init__(self, key):
        if not key.strip() or '\r' in key or '\n' in key:
            raise ValueError('Chave do provedor inválida')
        self.key = key

    async def search(self, prefixes):
        params = [('hashPrefixes', prefix) for prefix in prefixes]
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3), trust_env=False,
                                         cookie_jar=aiohttp.DummyCookieJar()) as session:
            async with session.get('https://safebrowsing.googleapis.com/v5/hashes:search',
                                   params=params, headers={'X-Goog-Api-Key': self.key},
                                   allow_redirects=False) as response:
                if response.status != 200:
                    raise ValueError('Provedor indisponível')
                body = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    body.extend(chunk)
                    if len(body) > 1048576:
                        raise ValueError('Resposta excedeu o limite')
                return decode_response(bytes(body))


def parse_reply(reply, requested):
    if not isinstance(reply, dict) or not re.fullmatch(r'[0-9]+(?:\.[0-9]{1,9})?s', str(reply.get('cacheDuration', ''))):
        raise ValueError('Validade inválida')
    seconds = float(reply['cacheDuration'][:-1])
    if not 0 < seconds < 315576000000:
        raise ValueError('Validade inválida')
    hashes = reply.get('fullHashes', [])
    if not isinstance(hashes, list):
        raise ValueError('Resposta inválida')
    grouped = {prefix: [] for prefix in requested}
    for item in hashes:
        full = base64.b64decode(item['fullHash'], validate=True)
        details = item['fullHashDetails']
        if len(full) != 32 or not isinstance(details, list):
            raise ValueError('Hash inválido')
        for detail in details:
            attributes = detail.get('attributes', [])
            if (not isinstance(detail.get('threatType'), str) or not isinstance(attributes, list)
                    or any(not isinstance(attribute, str) for attribute in attributes)):
                raise ValueError('Detalhe inválido')
        prefix = base64.b64encode(full[:4]).decode()
        if prefix not in grouped:
            raise ValueError('Prefixo não solicitado')
        grouped[prefix].append((full, details))
    return grouped, timedelta(seconds=max(seconds, 86400) if not hashes else seconds)


class ThreatService:
    def __init__(self, key='', transport=None, clock=lambda: datetime.now(timezone.utc)):
        self.transport = transport or (GoogleTransport(key) if key.strip() else None)
        self.clock = clock
        self.cache = {}
        self.lock = asyncio.Lock()

    async def fetch(self, prefixes):
        if len(self.cache) + len(set(prefixes) - self.cache.keys()) > 10000:
            raise ValueError('Cache cheio')
        grouped, ttl = parse_reply(await self.transport.search(prefixes), prefixes)
        received = self.clock()
        expires = received + ttl
        for prefix, matches in grouped.items():
            self.cache[prefix] = (matches, received, expires)

    async def check(self, url):
        values = candidates(url) if self.transport else None
        if values is None:
            return unverified()
        hashes, prefixes = values
        try:
            async with self.lock:
                now = self.clock()
                self.cache = {key: entry for key, entry in self.cache.items() if entry[2] > now}
                missing = [p for p in prefixes if p not in self.cache]
                if missing:
                    await self.fetch(missing)
                entries = [self.cache[p] for p in prefixes]
                if any(entry[0] for entry in entries) and len({entry[1] for entry in entries}) > 1:
                    await self.fetch(prefixes)
                    entries = [self.cache[p] for p in prefixes]
                checked, expires = min(e[1] for e in entries), min(e[2] for e in entries)
                state = evaluate(hashes, [m for entry in entries for m in entry[0]])
                now = self.clock()
                if now < checked or now >= expires or (state == 'THREAT' and now - checked >= timedelta(minutes=30)):
                    return unverified()
                if state == 'UNVERIFIED':
                    return unverified()
                return {'state': state, 'checkedAt': checked.isoformat(), 'expiresAt': expires.isoformat()}
        except (OSError, TimeoutError, aiohttp.ClientError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return unverified()


def evaluate(hashes, matches):
    unknown = False
    for full, details in matches:
        if not any(hmac.compare_digest(full, candidate) for candidate in hashes):
            continue
        if not details:
            unknown = True
        for detail in details:
            if detail.get('attributes') or detail['threatType'] not in {'MALWARE', 'SOCIAL_ENGINEERING'}:
                unknown = True
            else:
                return 'THREAT'
    return 'UNVERIFIED' if unknown else 'NO_MATCH'

"""HEAD limitado a destinos públicos, com DNS fixado durante a conexão."""

import asyncio
from dataclasses import dataclass
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import aiohttp
import dns.asyncresolver
import dns.exception
import dns.resolver


class ForbiddenDestination(ValueError):
    pass


@dataclass(frozen=True)
class Result:
    status: str
    transient: bool = False


def public_address(value):
    address = ipaddress.ip_address(value)
    if not address.is_global or address.is_multicast:
        return False
    if address.version == 6:
        excluded = ('2001::/23', '2001:db8::/32', '2002::/16', '3fff::/20')
        return address in ipaddress.ip_network('2000::/3') and not any(
            address in ipaddress.ip_network(network) for network in excluded)
    return address not in ipaddress.ip_network('192.88.99.0/24')


async def resolve(host):
    resolver = dns.asyncresolver.Resolver()

    async def records(kind):
        try:
            return [str(item) for item in await resolver.resolve(host, kind, lifetime=3, search=False)]
        except dns.resolver.NoAnswer:
            return []

    async with asyncio.timeout(3):
        groups = await asyncio.gather(records('A'), records('AAAA'))
    return [address for group in groups for address in group]


class DestinationPolicy:
    def __init__(self, lookup=resolve):
        self.lookup = lookup

    async def validate(self, url):
        try:
            parsed = urlsplit(url)
            host = parsed.hostname
            if (parsed.scheme not in {'http', 'https'} or not host or parsed.username is not None
                    or '%' in host or '\\' in url or any(ord(c) <= 32 or ord(c) == 127 for c in url)
                    or parsed.port == 0):
                raise ValueError()
            # Evita interpretações alternativas de IPv4 (decimal, octal, hexadecimal).
            try:
                literal = ipaddress.ip_address(host)
            except ValueError:
                if '.' not in host or host.rsplit('.', 1)[-1].isdigit() or host.lower().startswith('0x'):
                    raise ValueError()
                addresses = await self.lookup(host.encode('idna').decode('ascii'))
            else:
                addresses = [str(literal)]
            if not addresses or not all(public_address(address) for address in addresses):
                raise ValueError()
            return host.encode('idna').decode('ascii'), addresses
        except ValueError as error:
            raise ForbiddenDestination('Destino não permitido') from error


class PinnedResolver(aiohttp.abc.AbstractResolver):
    def __init__(self, host, addresses):
        self.host, self.addresses = host, addresses

    async def resolve(self, host, port=0, family=socket.AF_INET):
        if host.lower() != self.host.lower():
            raise OSError('Destino não autorizado')
        return [{'hostname': host, 'host': address, 'port': port,
                 'family': socket.AF_INET6 if ':' in address else socket.AF_INET,
                 'proto': 0, 'flags': socket.AI_NUMERICHOST} for address in self.addresses]

    async def close(self):
        pass


async def head(url, host, addresses):
    connector = aiohttp.TCPConnector(resolver=PinnedResolver(host, addresses),
                                    use_dns_cache=False, limit=1)
    timeout = aiohttp.ClientTimeout(total=5, connect=3, sock_read=3)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout, trust_env=False,
                                     cookie_jar=aiohttp.DummyCookieJar()) as session:
        async with session.head(url, allow_redirects=False) as response:
            return response.status, response.headers.get('Location')


class Probe:
    def __init__(self, policy=None, transport=head):
        self.policy = policy or DestinationPolicy()
        self.transport = transport

    async def check(self, url):
        try:
            host, addresses = await self.policy.validate(url)
            code, location = await self.transport(url, host, addresses)
            if 200 <= code < 300:
                return Result('ACESSIVEL')
            if 300 <= code < 400:
                if not location:
                    raise ForbiddenDestination('Redirecionamento sem destino')
                await self.policy.validate(urljoin(url, location))
                return Result('REDIRECIONADO')
            if code in (401, 403):
                return Result('REQUER_LOGIN')
            if code in (404, 410):
                return Result('QUEBRADO')
            return Result('SEM_RESPOSTA', code == 429 or 500 <= code < 600)
        except ForbiddenDestination:
            return Result('SEM_RESPOSTA')
        except (OSError, TimeoutError, dns.exception.DNSException, aiohttp.ClientError):
            return Result('SEM_RESPOSTA', True)

    async def verify(self, url):
        for attempt in range(3):
            result = await self.check(url)
            if not result.transient:
                break
        return result

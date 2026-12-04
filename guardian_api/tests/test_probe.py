import unittest
from unittest.mock import AsyncMock
from aiohttp import web

from guardian_api.probe import DestinationPolicy, ForbiddenDestination, Probe, Result, head


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_private_or_mixed_dns_before_transport(self):
        for addresses in (['127.0.0.1'], ['169.254.169.254'], ['::1'],
                          ['8.8.8.8', '10.0.0.1'], ['::ffff:127.0.0.1'], ['2002:0808:0808::1']):
            transport = AsyncMock()
            probe = Probe(DestinationPolicy(AsyncMock(return_value=addresses)), transport)
            with self.subTest(addresses=addresses):
                result = await probe.check('https://example.org')
                self.assertEqual(result, Result('SEM_RESPOSTA', False))
                transport.assert_not_awaited()

    async def test_redirect_is_validated_but_never_followed(self):
        lookup = AsyncMock(return_value=['8.8.8.8'])
        transport = AsyncMock(return_value=(302, 'http://127.0.0.1/private'))
        probe = Probe(DestinationPolicy(lookup), transport)
        self.assertEqual(await probe.check('https://example.org'), Result('SEM_RESPOSTA', False))
        transport.assert_awaited_once()
        transport.return_value = (302, '/new')
        self.assertEqual(await probe.check('https://example.org'), Result('REDIRECIONADO', False))

    async def test_http_classification_and_retry_limit(self):
        transport = AsyncMock()
        probe = Probe(DestinationPolicy(AsyncMock(return_value=['8.8.8.8'])), transport)
        for code, expected, attempts in [(200, 'ACESSIVEL', 1), (403, 'REQUER_LOGIN', 1),
                                         (404, 'QUEBRADO', 1), (410, 'QUEBRADO', 1),
                                         (429, 'SEM_RESPOSTA', 3), (503, 'SEM_RESPOSTA', 3)]:
            transport.reset_mock()
            transport.return_value = (code, None)
            with self.subTest(code=code):
                self.assertEqual((await probe.verify('https://example.org')).status, expected)
                self.assertEqual(transport.await_count, attempts)

    async def test_forbidden_urls(self):
        policy = DestinationPolicy(AsyncMock(return_value=['8.8.8.8']))
        for url in ('file:///etc/passwd', 'http://user:secret@example.org',
                    'http://example.org:99999', 'http://[fe80::1%25eth0]/', 'http://2130706433'):
            with self.subTest(url=url), self.assertRaises(ForbiddenDestination):
                await policy.validate(url)

    async def test_transport_uses_pinned_ip_and_does_not_follow_redirect(self):
        observed = []

        async def handler(request):
            observed.append((request.method, request.host, request.headers.get('Authorization')))
            return web.Response(status=302, headers={'Location': '/not-requested'})

        app = web.Application()
        app.router.add_route('*', '/', handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        port = runner.addresses[0][1]
        try:
            # Endereço local permitido apenas neste teste direto do transporte.
            result = await head(f'http://does-not-resolve.invalid:{port}/',
                                'does-not-resolve.invalid', ['127.0.0.1'])
            self.assertEqual(result, (302, '/not-requested'))
            self.assertEqual(observed, [('HEAD', f'does-not-resolve.invalid:{port}', None)])
        finally:
            await runner.cleanup()

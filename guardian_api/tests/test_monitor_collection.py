import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

from guardian_api.monitoring import Monitoring


class CollectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_and_tenant_probes_use_configured_destinations(self):
        monitor = Monitoring()
        monitor.save = Mock()
        monitor.tenants = Mock(return_value=[{'organization_id': 'tenant-id', 'hostname': 'tenant.example.org'}])
        env = {'DJANGO_APP_URL': 'http://django:8000',
               'STATUS_MONITOR_GLOBAL_URL': 'https://public.example.org/'}
        with patch.dict(os.environ, env), patch('guardian_api.monitoring.page_probe',
                                                new=AsyncMock(return_value=True)) as probe:
            await monitor.collect()
        self.assertEqual([call.args[0] for call in probe.await_args_list], [
            'https://public.example.org', 'https://public.example.org/projetos/',
            'https://public.example.org/entrar/', 'https://public.example.org/cadastrar/',
            'https://tenant.example.org/entrar/'])
        self.assertEqual(monitor.save.call_count, 5)
        monitor.save.assert_any_call('organizacao:tenant-id', True)

    async def test_page_probe_requires_success_and_marker_without_following_redirect(self):
        from aiohttp import web
        from guardian_api.monitoring import page_probe
        seen = []

        async def handler(request):
            seen.append(request.path)
            if request.path == '/redirect':
                return web.Response(status=302, headers={'Location': '/correct'})
            return web.Response(text='data-status-probe="inicio"' if request.path == '/correct' else 'login')

        app = web.Application()
        app.router.add_get('/{path}', handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        port = runner.addresses[0][1]
        try:
            # Transporte local controlado; a política SSRF tem testes separados.
            with patch('guardian_api.monitoring.DestinationPolicy.validate',
                       new=AsyncMock(return_value=('probe.invalid', ['127.0.0.1']))):
                for path, expected in (('correct', True), ('missing', False), ('redirect', False)):
                    self.assertEqual(await page_probe(f'http://probe.invalid:{port}/{path}',
                                                     'data-status-probe="inicio"'), expected)
            self.assertEqual(seen, ['/correct', '/missing', '/redirect'])
        finally:
            await runner.cleanup()

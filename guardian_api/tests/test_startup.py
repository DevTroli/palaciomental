import unittest

from guardian_api.__main__ import trusted_proxies, proxy_configuration


class StartupTests(unittest.TestCase):
    def test_proxy_trust_requires_explicit_networks(self):
        self.assertEqual(trusted_proxies(''), '')
        self.assertEqual(trusted_proxies('127.0.0.1, ::1'), '127.0.0.1,::1')
        for value in ('*', '0.0.0.0/0', '::/0', 'untrusted.example.org'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                trusted_proxies(value)

    def test_railway_trust_requires_opt_in_context_and_no_competing_allowlist(self):
        self.assertEqual(proxy_configuration({}), '')
        context = dict(RAILWAY_PROJECT_ID='project', RAILWAY_SERVICE_ID='api',
                       RAILWAY_ENVIRONMENT_ID='production')
        self.assertEqual(proxy_configuration(context), '')
        context['TRUST_RAILWAY_PROXY'] = 'true'
        self.assertEqual(proxy_configuration(context), '*')
        for key in ('RAILWAY_PROJECT_ID', 'RAILWAY_SERVICE_ID', 'RAILWAY_ENVIRONMENT_ID'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                proxy_configuration({k: v for k, v in context.items() if k != key})
        with self.assertRaises(ValueError):
            proxy_configuration({**context, 'FORWARDED_ALLOW_IPS': '*'})


class RailwayAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_forwarded_https_still_requires_token_and_http_is_rejected(self):
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
        from guardian_api.security import ServiceAuth

        async def endpoint(scope, receive, send):
            await send({'type': 'http.response.start', 'status': 204, 'headers': []})
            await send({'type': 'http.response.body', 'body': b''})

        app = ProxyHeadersMiddleware(ServiceAuth(endpoint, secret='test-token'), trusted_hosts='*')
        for token, proto, expected in ((b'', b'https', 401), (b'Bearer wrong', b'https', 401),
                                        (b'Bearer test-token', b'http', 403),
                                        (b'Bearer test-token', b'https', 204)):
            with self.subTest(token=bool(token), proto=proto):
                messages = []

                async def receive():
                    return {'type': 'http.request', 'body': b'', 'more_body': False}

                async def send(message):
                    messages.append(message)

                await app({'type': 'http', 'scheme': 'http', 'method': 'POST',
                           'path': '/v1/guardiao/links/results', 'client': ('192.0.2.1', 1234),
                           'headers': [(b'authorization', token), (b'x-forwarded-proto', proto)]},
                          receive, send)
                self.assertEqual(messages[0]['status'], expected)

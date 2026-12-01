import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from guardian_api.security import ServiceAuth


class ServiceAuthTests(unittest.TestCase):
    def client(self, **options):
        app = FastAPI()

        @app.post('/v1/guardiao/links')
        async def links():
            return {'accepted': True}

        @app.put('/v1/guardiao/tenants')
        async def tenants():
            return {'accepted': True}

        app.add_middleware(ServiceAuth, secret='test-only-token', **options)
        return TestClient(app, base_url='https://testserver')

    def test_authentication_precedes_body_and_transport(self):
        client = self.client()
        for headers in ({}, {'Authorization': 'Bearer wrong'}):
            with self.subTest(headers=headers):
                response = client.post('/v1/guardiao/links', headers=headers,
                                       content=b'x' * 65537)
                self.assertEqual(response.status_code, 401)

    def test_https_required_and_forwarded_header_not_trusted(self):
        client = self.client()
        response = client.post('http://testserver/v1/guardiao/links', headers={
            'Authorization': 'Bearer test-only-token', 'X-Forwarded-Proto': 'https'})
        self.assertEqual(response.status_code, 403)

    def test_authenticated_body_limits_include_chunked_requests(self):
        client = self.client()
        headers = {'Authorization': 'Bearer test-only-token'}
        self.assertEqual(client.post('/v1/guardiao/links', headers=headers,
                                     content=b'x' * 65536).status_code, 200)
        self.assertEqual(client.post('/v1/guardiao/links', headers=headers,
                                     content=iter([b'x' * 32768] * 3)).status_code, 413)
        self.assertEqual(client.put('/v1/guardiao/tenants', headers=headers,
                                    content=b'x' * 70000).status_code, 200)
        self.assertEqual(client.put('/v1/guardiao/tenants', headers=headers,
                                    content=b'x' * (1048576 + 1)).status_code, 413)

    def test_missing_secret_fails_startup(self):
        for secret in ('', '   '):
            with self.subTest(secret=secret), self.assertRaises(ValueError):
                ServiceAuth(None, secret=secret)

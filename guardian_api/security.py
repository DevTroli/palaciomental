"""Autenticação antes da leitura do corpo ou acesso ao banco."""

import hashlib
import hmac

from starlette.responses import Response


class ServiceAuth:
    def __init__(self, app, *, secret, local_http=False):
        if not secret or not secret.strip():
            raise ValueError('Token de serviço não configurado')
        self.app = app
        self.digest = hashlib.sha256(secret.encode()).digest()
        self.local_http = local_http

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        protected = path.startswith('/v1/guardiao/') or path == '/v1/status'
        if scope['type'] != 'http' or not protected:
            return await self.app(scope, receive, send)
        headers = dict(scope['headers'])
        auth = headers.get(b'authorization', b'')
        valid = (len(auth) <= 4096 and auth.startswith(b'Bearer ') and len(auth) > 7
                 and hmac.compare_digest(self.digest, hashlib.sha256(auth[7:]).digest()))
        if not valid:
            return await Response(status_code=401)(scope, receive, send)
        # Somente o servidor ASGI configura o esquema após validar o proxy.
        if scope['scheme'] != 'https' and not self.local_http:
            return await Response(status_code=403)(scope, receive, send)
        limit = 1048576 if path == '/v1/guardiao/tenants' and scope['method'] == 'PUT' else 65536
        body = bytearray()
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            body.extend(message.get('body', b''))
            if len(body) > limit:
                return await Response(status_code=413)(scope, receive, send)
            if not message.get('more_body', False):
                break
        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {'type': 'http.request', 'body': bytes(body), 'more_body': False}

        await self.app(scope, bounded_receive, send)

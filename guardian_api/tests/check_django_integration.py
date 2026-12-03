"""Executar pelo manage.py shell somente em Compose descartável autorizado."""

import json
import os
import time
from urllib.request import Request, urlopen
from uuid import uuid4


def run():
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.db import connection
    from plataforma.guardiao_consulta import consultar_links, consultar_ameacas
    from plataforma.models import GuardiaoLinkPendente, Project, ProjectLink
    from plataforma.rls import rls_context

    if (os.environ.get('GUARDIAN_DISPOSABLE_TEST') != '1' or not settings.DEBUG
            or settings.STATUS_API_URL != 'http://status-api:8080/v1/status'
            or os.environ.get('RAILWAY_ENVIRONMENT_NAME')):
        raise RuntimeError('Use somente o Compose descartável com GUARDIAN_DISPOSABLE_TEST=1')
    with connection.cursor() as cursor:
        cursor.execute('SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user')
        assert cursor.fetchone() == (False, False)
    with rls_context('global'):
        user = get_user_model().objects.create_user(username='guardiao-e2e-' + uuid4().hex)
        project = Project.objects.create(owner=user, title='Ensaio descartável', direction='Integração')
        link = ProjectLink.objects.create(project=project, label='SSRF', url='http://127.0.0.1/private')
        link_id = link.pk
        for _ in range(60):
            results = consultar_links([link])
            if results and link_id in results:
                assert results[link_id]['status'] == 'SEM_RESPOSTA'
                assert not GuardiaoLinkPendente.objects.filter(pk=link_id).exists()
                break
            time.sleep(1)
        else:
            raise AssertionError('Worker não concluiu a verificação')
        assert consultar_ameacas(['https://example.org']) == ['UNVERIFIED']
        link.delete()
        for _ in range(60):
            if not GuardiaoLinkPendente.objects.filter(pk=link_id).exists():
                request = Request('http://status-api:8080/v1/guardiao/links/results',
                                  data=json.dumps({'link_ids': [link_id]}).encode(),
                                  headers={'Authorization': 'Bearer ' + settings.GUARDIAO_SERVICE_TOKEN,
                                           'Content-Type': 'application/json'})
                with urlopen(request, timeout=3) as response:
                    assert json.load(response) == []
                break
            time.sleep(1)
        else:
            raise AssertionError('Worker não sincronizou a exclusão')
        project.delete()
        user.delete()
    print('Integração aprovada: role restrita, fila, consulta, ameaça não verificada e exclusão.')


if __name__ == '__main__':
    run()

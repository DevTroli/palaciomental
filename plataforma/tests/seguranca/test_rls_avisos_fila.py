from unittest import skipUnless
from django.contrib.auth import get_user_model
from django.db import connection, transaction, DatabaseError
from django.test import TestCase
from plataforma import rls
from plataforma.models import Organizacao, DominioOrganizacao, Notification, Project, ProjectLink, GuardiaoLinkPendente
from plataforma.notifications import create_notification


@skipUnless(connection.vendor == 'postgresql', 'RLS exige PostgreSQL')
class AvisosFilaRLSTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='destinatario')
        self.other = get_user_model().objects.create_user(username='outro-destinatario')
        self.orgs = [Organizacao.objects.create(nome=n, slug=n) for n in ('a', 'b')]
        self.notes = []
        self.links = []
        for org in self.orgs:
            DominioOrganizacao.objects.create(organizacao=org, hostname=f'{org.slug}.example')
            self.notes.append(Notification.objects.create(recipient=self.user, kind='legado', message=org.slug, url=f'https://{org.slug}.example/projetos/'))
            project = Project.objects.create(owner=self.user, title=org.slug, organizacao=org)
            self.links.append(ProjectLink.objects.create(project=project, label=org.slug, url='https://example.org'))
        Notification.objects.create(recipient=self.other, kind='pessoal', message='Privado')

    def test_avisos_sem_filtro_respeitam_destinatario_e_tenant(self):
        for org, note in zip(self.orgs, self.notes):
            with rls.rls_context(rls.MODE_TENANT, org.pk, user_id=self.user.pk):
                self.assertEqual(list(Notification.objects.values_list('pk', flat=True)), [note.pk])
                self.assertEqual(Notification.objects.all().update(message='Lido'), 1)
                with self.assertRaises(DatabaseError) as denied, transaction.atomic():
                    Notification.objects.all().update(recipient=self.other)
                self.assertEqual(denied.exception.__cause__.sqlstate, '42501')
        with rls.rls_context(rls.MODE_GLOBAL, user_id=self.user.pk):
            self.assertEqual(Notification.objects.count(), 2)
        with rls.rls_context(rls.MODE_GLOBAL):
            self.assertFalse(Notification.objects.exists())

    def test_criacao_interna_restauracao_e_fila_apos_exclusao(self):
        with rls.rls_context(rls.MODE_TENANT, self.orgs[0].pk, user_id=self.user.pk):
            create_notification(recipient=self.other, kind='aviso', message='Outro', scope_organization=self.orgs[0])
            self.assertEqual(Notification.objects.count(), 1)
            self.assertEqual(list(GuardiaoLinkPendente.objects.values_list('pk', flat=True)), [self.links[0].pk])
            self.assertEqual(GuardiaoLinkPendente.objects.all().update(quarentena=True), 0)
            link_id = self.links[0].pk
            self.links[0].delete()
            self.assertFalse(GuardiaoLinkPendente.objects.exists())
        self.assertTrue(GuardiaoLinkPendente.objects.filter(pk=link_id).exists())
        with rls.rls_context(rls.MODE_DENY):
            self.assertFalse(Notification.objects.exists())
            self.assertFalse(GuardiaoLinkPendente.objects.exists())

"""Acesso institucional e leitura pessoal sem consultas entre tenants."""
from datetime import timedelta
from unittest import skipUnless
from django.contrib.auth import get_user_model
from django.db import connection, transaction, DatabaseError
from django.test import TestCase
from django.utils import timezone
from plataforma import rls
from plataforma.models import Organizacao, MembroOrganizacao, ConviteOrganizacao


@skipUnless(connection.vendor == 'postgresql', 'RLS exige PostgreSQL')
class AfiliacoesRLSTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='afiliado')
        self.other = get_user_model().objects.create_user(username='outro')
        self.orgs = [Organizacao.objects.create(nome=n, slug=n) for n in ('a', 'b')]
        for org in self.orgs:
            for user in (self.user, self.other):
                MembroOrganizacao.objects.create(organizacao=org, usuario=user)
            ConviteOrganizacao.objects.create(organizacao=org, convidado_por=self.user,
                email='local@example.invalid', hash_token=org.slug,
                expira_em=timezone.now() + timedelta(days=1))

    def test_global_le_apenas_proprias_afiliacoes_sem_permitir_mutacao(self):
        with rls.rls_context(rls.MODE_GLOBAL, user_id=self.user.pk):
            self.assertEqual(MembroOrganizacao.objects.count(), 2)
            self.assertFalse(MembroOrganizacao.objects.exclude(usuario=self.user).exists())
            self.assertFalse(ConviteOrganizacao.objects.exists())
            self.assertEqual(MembroOrganizacao.objects.all().update(papel='gestor'), 0)
            self.assertEqual(MembroOrganizacao.objects.all().delete()[0], 0)
        with rls.rls_context(rls.MODE_GLOBAL):
            self.assertFalse(MembroOrganizacao.objects.exists())

    def test_tenant_nega_leitura_e_escrita_cruzada(self):
        with rls.rls_context(rls.MODE_TENANT, self.orgs[0].pk):
            self.assertEqual(MembroOrganizacao.objects.count(), 2)
            self.assertEqual(ConviteOrganizacao.objects.count(), 1)
            for model in (MembroOrganizacao, ConviteOrganizacao):
                with self.assertRaises(DatabaseError) as denied, transaction.atomic():
                    model.objects.all().update(organizacao=self.orgs[1])
                self.assertEqual(denied.exception.__cause__.sqlstate, '42501')
        with rls.rls_context(rls.MODE_DENY):
            self.assertFalse(MembroOrganizacao.objects.exists())
            self.assertFalse(ConviteOrganizacao.objects.exists())

    def test_usuario_restaurado_apos_contexto_aninhado_e_excecao(self):
        with rls.rls_context(rls.MODE_GLOBAL, user_id=self.user.pk):
            with self.assertRaises(ValueError):
                with rls.rls_context(rls.MODE_GLOBAL, user_id=self.other.pk):
                    self.assertEqual(set(MembroOrganizacao.objects.values_list('usuario_id', flat=True)), {self.other.pk})
                    raise ValueError('teste')
            self.assertEqual(set(MembroOrganizacao.objects.values_list('usuario_id', flat=True)), {self.user.pk})

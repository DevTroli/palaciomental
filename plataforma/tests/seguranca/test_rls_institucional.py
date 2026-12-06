"""RLS institucional exercitada sem filtros ORM de organização."""
from datetime import timedelta
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import connection, transaction, DatabaseError
from django.test import TestCase
from django.utils import timezone

from plataforma import rls
from plataforma.models import (
    Organizacao, ProgramaInstitucional, Turma, Grupo, Project, ProjectLink,
    MembroTurma, SolicitacaoTurma, MembroGrupo, SolicitacaoGrupo, ConviteGrupo,
    VinculoProjetoInstitucional,
)


@skipUnless(connection.vendor == "postgresql", "RLS exige PostgreSQL")
class EstruturaRLSTests(TestCase):
    def setUp(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user")
            self.assertEqual(cursor.fetchone(), (False, False))
        self.user = get_user_model().objects.create_user(username="estrutura-rls")
        self.contexts = []
        for slug in ("a", "b"):
            org = Organizacao.objects.create(slug=slug, nome=slug)
            program = ProgramaInstitucional.objects.create(organizacao=org, nome=slug, slug=slug, criado_por=self.user)
            turma = Turma.objects.create(programa=program, nome=slug, criado_por=self.user)
            group = Grupo.objects.create(turma=turma, nome=slug, criado_por=self.user)
            project = Project.objects.create(organizacao=org, owner=self.user, title=slug)
            specs = (
                (ProjectLink, {"turma": turma, "url": "https://example.org", "label": slug}, "turma"),
                (VinculoProjetoInstitucional, {"projeto": project, "turma": turma, "grupo": group, "vinculado_por": self.user}, "turma"),
                (ConviteGrupo, {"grupo": group, "convidado_por": self.user, "hash_token": slug,
                               "email": "local@example.invalid", "expira_em": timezone.now() + timedelta(days=1)}, "grupo"),
                (MembroGrupo, {"grupo": group, "usuario": self.user}, "grupo"),
                (SolicitacaoGrupo, {"grupo": group, "usuario": self.user}, "grupo"),
                (MembroTurma, {"turma": turma, "usuario": self.user}, "turma"),
                (SolicitacaoTurma, {"turma": turma, "usuario": self.user}, "turma"),
            )
            rows = []
            for model, values, parent in specs:
                rows.append((model, model.objects.create(**values), values, parent))
            rows.extend((
                (Grupo, group, {"turma": turma, "nome": slug, "criado_por": self.user}, "turma"),
                (Turma, turma, {"programa": program, "nome": slug, "criado_por": self.user}, "programa"),
                (ProgramaInstitucional, program, {"organizacao": org, "nome": slug, "slug": slug, "criado_por": self.user}, "organizacao"),
            ))
            self.contexts.append((org, rows))

    def test_tabelas_sem_filtro_separam_tenants_e_negam_global_ou_ausente(self):
        for org, rows in self.contexts:
            with rls.rls_context(rls.MODE_TENANT, org.pk):
                for model, row, _, _ in rows:
                    with self.subTest(model=model.__name__, org=org.slug):
                        self.assertEqual(list(model.objects.values_list("pk", flat=True)), [row.pk])
        for mode in (rls.MODE_GLOBAL, rls.MODE_DENY):
            with rls.rls_context(mode):
                for model, _, _, _ in self.contexts[0][1]:
                    self.assertFalse(model.objects.exists(), model.__name__)

    def test_escritas_sem_filtro_nao_atravessam_tenants(self):
        org, own_rows = self.contexts[0]
        foreign_rows = self.contexts[1][1]
        with rls.rls_context(rls.MODE_TENANT, org.pk):
            for (model, own, own_values, parent), (_, foreign, foreign_values, _) in zip(own_rows, foreign_rows):
                with self.subTest(model=model.__name__):
                    with self.assertRaises(DatabaseError) as denied, transaction.atomic():
                        model.objects.create(**foreign_values)
                    self.assertEqual(denied.exception.__cause__.sqlstate, "42501")
                    with self.assertRaises(DatabaseError) as denied, transaction.atomic():
                        model.objects.all().update(**{parent: foreign_values[parent]})
                    self.assertEqual(denied.exception.__cause__.sqlstate, "42501")
                    self.assertEqual(model.objects.all().update(**{parent: own_values[parent]}), 1)
                    model.objects.all().delete()
        for model, foreign, _, _ in foreign_rows:
            self.assertTrue(model.objects.filter(pk=foreign.pk).exists(), model.__name__)

    def test_links_pessoais_e_de_projeto_seguem_o_mesmo_escopo(self):
        personal = Project.objects.create(owner=self.user, title="Pessoal")
        link = ProjectLink.objects.create(project=personal, label="Pessoal", url="https://example.org")
        with rls.rls_context(rls.MODE_GLOBAL):
            self.assertEqual(list(ProjectLink.objects.values_list("pk", flat=True)), [link.pk])
        with rls.rls_context(rls.MODE_TENANT, self.contexts[0][0].pk):
            self.assertFalse(ProjectLink.objects.filter(pk=link.pk).exists())
            with self.assertRaises(DatabaseError) as denied, transaction.atomic():
                ProjectLink.objects.create(project=personal, label="Inválido", url="https://example.org")
            self.assertEqual(denied.exception.__cause__.sqlstate, "42501")

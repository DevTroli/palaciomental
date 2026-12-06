"""Consultas diretas às interações devem respeitar o projeto e seu escopo."""
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import connection, transaction, DatabaseError
from django.test import TestCase

from plataforma import rls
from plataforma.models import (
    Organizacao, Project, ProjectMember, ProjectComment, ProjectVote,
    ProjectMilestone, CollaborationRequest,
)


@skipUnless(connection.vendor == "postgresql", "RLS exige PostgreSQL")
class InteracoesRLSTests(TestCase):
    def setUp(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user")
            self.assertEqual(cursor.fetchone(), (False, False), "Execute com role comum")
        self.user = get_user_model().objects.create_user(username="interacoes")
        self.a = Organizacao.objects.create(slug="a", nome="A")
        self.b = Organizacao.objects.create(slug="b", nome="B")
        self.projects = [Project.objects.create(owner=self.user, title=str(i), organizacao=org)
                         for i, org in enumerate((self.a, self.b, None))]
        self.factories = (
            (ProjectMember, {"user": self.user}),
            (ProjectComment, {"author": self.user, "content": "Original"}),
            (ProjectVote, {"user": self.user}),
            (ProjectMilestone, {"author": self.user, "title": "Etapa", "description": "Original"}),
            (CollaborationRequest, {"requester": self.user, "message": "Original"}),
        )
        for model, values in self.factories:
            for project in self.projects:
                model.objects.create(project=project, **values)

    def test_leitura_sem_filtro_e_restauracao_dos_escopos(self):
        cases = ((rls.MODE_TENANT, self.a.pk, [self.projects[0].pk]),
                 (rls.MODE_TENANT, self.b.pk, [self.projects[1].pk]),
                 (rls.MODE_GLOBAL, None, [self.projects[2].pk]),
                 (rls.MODE_DENY, None, []), (rls.MODE_TENANT, None, []))
        before = rls.current_context()
        for mode, tenant, expected in cases:
            with rls.rls_context(mode, tenant):
                for model, _ in self.factories:
                    with self.subTest(model=model.__name__, mode=mode, tenant=tenant):
                        self.assertEqual(list(model.objects.values_list("project_id", flat=True)), expected)
        self.assertEqual(rls.current_context(), before)
        for model, _ in self.factories:
            self.assertEqual(model.objects.count(), 3)

    def test_escritas_cruzadas_e_operacoes_sem_filtro(self):
        with rls.rls_context(rls.MODE_TENANT, self.a.pk):
            for model, values in self.factories:
                with self.subTest(model=model.__name__):
                    for foreign in self.projects[1:]:
                        with self.assertRaises(DatabaseError) as denied, transaction.atomic():
                            model.objects.create(project=foreign, **values)
                        self.assertEqual(denied.exception.__cause__.sqlstate, "42501")
                        with self.assertRaises(DatabaseError) as denied, transaction.atomic():
                            model.objects.all().update(project=foreign)
                        self.assertEqual(denied.exception.__cause__.sqlstate, "42501")
                    self.assertEqual(model.objects.all().update(project=self.projects[0]), 1)
                    self.assertEqual(model.objects.all().delete()[0], 1)
        for model, _ in self.factories:
            self.assertEqual(set(model.objects.values_list("project_id", flat=True)),
                             {self.projects[1].pk, self.projects[2].pk})

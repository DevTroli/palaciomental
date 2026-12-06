"""Estende o escopo do projeto às suas interações, sem alterar dados."""
from django.db import migrations

TABLES = (
    "plataforma_projectmember", "plataforma_projectcomment",
    "plataforma_projectvote", "plataforma_projectmilestone",
    "plataforma_collaborationrequest",
)


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in TABLES:
        # A subconsulta também passa pela política RLS do projeto.
        expression = f"EXISTS (SELECT 1 FROM plataforma_project p WHERE p.id = {table}.project_id)"
        schema_editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        schema_editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        schema_editor.execute(
            f"CREATE POLICY pm_interacao_escopo ON {table} FOR ALL "
            f"USING ({expression}) WITH CHECK ({expression})"
        )


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in TABLES:
        schema_editor.execute(f"DROP POLICY pm_interacao_escopo ON {table}")
        schema_editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        schema_editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


class Migration(migrations.Migration):
    dependencies = [("plataforma", "0044_padronizar_indices")]
    operations = [migrations.RunPython(forwards, backwards)]

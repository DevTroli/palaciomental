"""Afiliações e convites privados; leitura pessoal de afiliações no global."""
from django.db import migrations

SYSTEM = "coalesce(current_setting('app.rls_mode', true), '') = 'system'"
TENANT = """coalesce(current_setting('app.rls_mode', true), '') = 'tenant'
    AND organizacao_id = nullif(current_setting('app.tenant_id', true), '')::uuid"""
OWN = """coalesce(current_setting('app.rls_mode', true), '') = 'global'
    AND usuario_id = nullif(current_setting('app.user_id', true), '')::integer"""
TABLES = ("plataforma_membroorganizacao", "plataforma_conviteorganizacao")


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in TABLES:
        write = f"({SYSTEM}) OR ({TENANT})"
        read = f"({write}) OR ({OWN})" if table == TABLES[0] else write
        schema_editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        schema_editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        schema_editor.execute(f"CREATE POLICY pm_acesso_leitura ON {table} FOR SELECT USING ({read})")
        schema_editor.execute(f"CREATE POLICY pm_acesso_criacao ON {table} FOR INSERT WITH CHECK ({write})")
        schema_editor.execute(f"CREATE POLICY pm_acesso_edicao ON {table} FOR UPDATE USING ({write}) WITH CHECK ({write})")
        schema_editor.execute(f"CREATE POLICY pm_acesso_exclusao ON {table} FOR DELETE USING ({write})")


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in TABLES:
        for operation in ("leitura", "criacao", "edicao", "exclusao"):
            schema_editor.execute(f"DROP POLICY pm_acesso_{operation} ON {table}")
        schema_editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        schema_editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


class Migration(migrations.Migration):
    dependencies = [("plataforma", "0046_rls_estrutura_institucional")]
    operations = [migrations.RunPython(forwards, backwards)]

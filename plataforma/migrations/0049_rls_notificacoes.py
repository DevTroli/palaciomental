"""Restringe avisos ao destinatário e preserva vínculos antigos por domínio."""
from django.db import migrations

TABLE = 'plataforma_notification'
SYSTEM = "coalesce(current_setting('app.rls_mode', true), '') = 'system'"
USER = "nullif(current_setting('app.user_id', true), '')::integer"
TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"
READ = f"""({SYSTEM}) OR (
    recipient_id = {USER} AND (
        (current_setting('app.rls_mode', true) = 'global' AND (
            kind <> 'status_incident_tenant' OR EXISTS (
                SELECT 1 FROM plataforma_membroorganizacao m
                JOIN plataforma_organizacao o ON o.id = m.organizacao_id
                WHERE m.organizacao_id = scope_organization_id AND m.usuario_id = {USER}
                AND m.status = 'ativa' AND o.status = 'ativa')))
        OR (current_setting('app.rls_mode', true) = 'tenant' AND (
            scope_organization_id = {TENANT} OR (scope_organization_id IS NULL AND (
                kind = 'status_incident_global' OR EXISTS (
                    SELECT 1 FROM plataforma_dominioorganizacao d
                    WHERE d.organizacao_id = {TENANT} AND d.status_verificacao = 'ativo'
                    AND (starts_with(url, 'https://' || d.hostname || '/')
                         OR starts_with(url, 'http://' || d.hostname || '/')))))))
    ))"""


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(f'ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY')
    schema_editor.execute(f'ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY')
    schema_editor.execute(f'CREATE POLICY pm_aviso_leitura ON {TABLE} FOR SELECT USING ({READ})')
    schema_editor.execute(f'CREATE POLICY pm_aviso_criacao ON {TABLE} FOR INSERT WITH CHECK ({SYSTEM})')
    schema_editor.execute(f'CREATE POLICY pm_aviso_edicao ON {TABLE} FOR UPDATE USING ({READ}) WITH CHECK ({READ})')
    schema_editor.execute(f'CREATE POLICY pm_aviso_exclusao ON {TABLE} FOR DELETE USING ({READ})')


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    for operation in ('leitura', 'criacao', 'edicao', 'exclusao'):
        schema_editor.execute(f'DROP POLICY pm_aviso_{operation} ON {TABLE}')
    schema_editor.execute(f'ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY')
    schema_editor.execute(f'ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY')


class Migration(migrations.Migration):
    dependencies = [('plataforma', '0048_rls_fila_guardiao')]
    operations = [migrations.RunPython(forwards, backwards)]

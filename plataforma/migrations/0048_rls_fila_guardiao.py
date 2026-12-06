"""Pendências visíveis pelo link; mutações reservadas ao fluxo interno."""
from django.db import migrations

TABLE = 'plataforma_guardiaolinkpendente'
SYSTEM = "coalesce(current_setting('app.rls_mode', true), '') = 'system'"
READ = f"({SYSTEM}) OR EXISTS (SELECT 1 FROM plataforma_projectlink l WHERE l.id = link_id)"


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(f'ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY')
    schema_editor.execute(f'ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY')
    schema_editor.execute(f'CREATE POLICY pm_fila_leitura ON {TABLE} FOR SELECT USING ({READ})')
    schema_editor.execute(f'CREATE POLICY pm_fila_interna ON {TABLE} FOR ALL USING ({SYSTEM}) WITH CHECK ({SYSTEM})')


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(f'DROP POLICY pm_fila_leitura ON {TABLE}')
    schema_editor.execute(f'DROP POLICY pm_fila_interna ON {TABLE}')
    schema_editor.execute(f'ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY')
    schema_editor.execute(f'ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY')


class Migration(migrations.Migration):
    dependencies = [('plataforma', '0047_rls_afiliacoes_convites')]
    operations = [migrations.RunPython(forwards, backwards)]

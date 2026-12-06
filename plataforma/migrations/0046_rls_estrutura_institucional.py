"""Isola programas, participação, vínculos e referências sem reescrever dados."""
from django.db import migrations

SYSTEM = "coalesce(current_setting('app.rls_mode', true), '') = 'system'"
TENANT = """coalesce(current_setting('app.rls_mode', true), '') = 'tenant'
    AND organizacao_id = nullif(current_setting('app.tenant_id', true), '')::uuid"""
PARENTS = {
    "turma": ("programainstitucional", "programa_id"),
    "grupo": ("turma", "turma_id"),
    "membroturma": ("turma", "turma_id"),
    "solicitacaoturma": ("turma", "turma_id"),
    "membrogrupo": ("grupo", "grupo_id"),
    "solicitacaogrupo": ("grupo", "grupo_id"),
    "convitegrupo": ("grupo", "grupo_id"),
}


def policies():
    result = {"programainstitucional": f"({SYSTEM}) OR ({TENANT})"}
    for child, (parent, column) in PARENTS.items():
        result[child] = (f"({SYSTEM}) OR EXISTS (SELECT 1 FROM plataforma_{parent} p "
                         f"WHERE p.id = plataforma_{child}.{column})")
    result["projectlink"] = f"""({SYSTEM}) OR
        EXISTS (SELECT 1 FROM plataforma_project p WHERE p.id = project_id) OR
        EXISTS (SELECT 1 FROM plataforma_turma t WHERE t.id = turma_id)"""
    # Exige projeto e turma do mesmo tenant; grupo, quando informado, da mesma turma.
    result["vinculoprojetoinstitucional"] = f"""({SYSTEM}) OR EXISTS (
        SELECT 1 FROM plataforma_project p
        JOIN plataforma_turma t ON t.id = turma_id
        JOIN plataforma_programainstitucional pr ON pr.id = t.programa_id
        WHERE p.id = projeto_id AND p.organizacao_id = pr.organizacao_id
        AND (grupo_id IS NULL OR EXISTS (
            SELECT 1 FROM plataforma_grupo g WHERE g.id = grupo_id AND g.turma_id = t.id)))"""
    return result


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for name, expression in policies().items():
        table = f"plataforma_{name}"
        schema_editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        schema_editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        schema_editor.execute(f"CREATE POLICY pm_estrutura_escopo ON {table} FOR ALL "
                              f"USING ({expression}) WITH CHECK ({expression})")


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for name in reversed(policies()):
        table = f"plataforma_{name}"
        schema_editor.execute(f"DROP POLICY pm_estrutura_escopo ON {table}")
        schema_editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        schema_editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


class Migration(migrations.Migration):
    dependencies = [("plataforma", "0045_rls_interacoes_projeto")]
    operations = [migrations.RunPython(forwards, backwards)]

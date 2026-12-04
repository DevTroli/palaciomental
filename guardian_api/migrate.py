"""Release transacional; preserva o histórico existente e recusa divergências."""

import os
import time

import psycopg
from psycopg.rows import dict_row

from guardian_api.migration_history import MIGRATIONS, expected_history, validate_rows


def migration_config(env):
    required = ('POSTGRES_HOST', 'POSTGRES_PORT', 'POSTGRES_DB',
                'GUARDIAO_MIGRATION_USER', 'GUARDIAO_MIGRATION_PASSWORD')
    if any(not env.get(key, '').strip() for key in required):
        raise ValueError('Configure destino e credenciais de migração')
    port = int(env['POSTGRES_PORT'])
    if not 1 <= port <= 65535:
        raise ValueError('Porta de banco inválida')
    return dict(host=env['POSTGRES_HOST'], port=port, dbname=env['POSTGRES_DB'],
                user=env['GUARDIAO_MIGRATION_USER'], password=env['GUARDIAO_MIGRATION_PASSWORD'],
                connect_timeout=5, row_factory=dict_row)


def migrate(connection):
    expected = expected_history()
    with connection.transaction():
        connection.execute("SET LOCAL lock_timeout='15s'")
        connection.execute("SET LOCAL statement_timeout='60s'")
        connection.execute("SELECT pg_advisory_xact_lock(hashtext('guardiao:release'))")
        exists = connection.execute("SELECT to_regclass('guardiao.flyway_schema_history') AS name").fetchone()['name']
        if not exists:
            tables = connection.execute("SELECT 1 FROM pg_tables WHERE schemaname='guardiao' LIMIT 1").fetchone()
            if tables:
                raise ValueError('Schema existente sem histórico; transição manual necessária')
            connection.execute('CREATE SCHEMA IF NOT EXISTS guardiao')
            connection.execute('''CREATE TABLE guardiao.flyway_schema_history (
                installed_rank integer PRIMARY KEY, version varchar(50), description varchar(200) NOT NULL,
                type varchar(20) NOT NULL, script varchar(1000) NOT NULL, checksum integer,
                installed_by varchar(100) NOT NULL, installed_on timestamp NOT NULL DEFAULT now(),
                execution_time integer NOT NULL, success boolean NOT NULL)''')
            connection.execute('CREATE INDEX flyway_schema_history_s_idx ON guardiao.flyway_schema_history(success)')
        connection.execute('LOCK TABLE guardiao.flyway_schema_history IN EXCLUSIVE MODE')
        rows = connection.execute('SELECT * FROM guardiao.flyway_schema_history ORDER BY installed_rank').fetchall()
        applied = {row['version'] for row in rows if row['type'] != 'SCHEMA'}
        ordered = sorted(expected, key=int)
        if applied != set(ordered[:len(applied)]):
            raise ValueError('Histórico fora de ordem ou desconhecido')
        validate_rows(rows, {version: expected[version] for version in applied})
        rank = max((row['installed_rank'] for row in rows), default=0)
        count = 0
        for version in ordered:
            if version in applied:
                continue
            script, digest = expected[version]
            started = time.monotonic()
            connection.execute((MIGRATIONS / script).read_text(encoding='utf-8'))
            rank += 1
            description = script.split('__', 1)[1][:-4].replace('_', ' ')
            connection.execute('''INSERT INTO guardiao.flyway_schema_history
                (installed_rank,version,description,type,script,checksum,installed_by,execution_time,success)
                VALUES (%s,%s,%s,'SQL',%s,%s,current_user,%s,true)''',
                (rank, version, description, script, digest, int((time.monotonic() - started) * 1000)))
            count += 1
        validate_rows(connection.execute('SELECT * FROM guardiao.flyway_schema_history').fetchall(), expected)
        return count


def grant_runtime(connection, role):
    info = connection.execute('SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=%s', (role,)).fetchone()
    if not info or info['rolsuper'] or info['rolbypassrls']:
        raise ValueError('A role da API deve existir sem SUPERUSER ou BYPASSRLS')
    target = psycopg.sql.Identifier(role)
    connection.execute(psycopg.sql.SQL('GRANT USAGE ON SCHEMA guardiao TO {}').format(target))
    tables = connection.execute("SELECT tablename FROM pg_tables WHERE schemaname='guardiao'").fetchall()
    for table in tables:
        name = psycopg.sql.Identifier('guardiao', table['tablename'])
        privileges = 'SELECT' if table['tablename'] == 'flyway_schema_history' else 'SELECT, INSERT, UPDATE, DELETE'
        connection.execute(psycopg.sql.SQL('GRANT ' + privileges + ' ON TABLE {} TO {}').format(name, target))
    connection.execute(psycopg.sql.SQL(
        'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA guardiao TO {}').format(target))


def main():
    try:
        with psycopg.connect(**migration_config(os.environ)) as connection:
            with connection.transaction():
                count = migrate(connection)
                grant_runtime(connection, os.environ['POSTGRES_USER'])
    except Exception:
        raise SystemExit('Release interrompido. Confira destino, permissões e histórico; nenhum reparo automático foi executado.') from None
    print(f'Guardião: {count} migrations aplicadas; histórico validado.')


if __name__ == '__main__':
    main()

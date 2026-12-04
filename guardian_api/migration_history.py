"""Validação somente leitura do histórico existente; nunca faz repair ou baseline."""

from pathlib import Path
import re
import zlib

from guardian_api.repository import LinkRepository

MIGRATIONS = Path(__file__).parent / 'migrations'


def checksum(content):
    # Flyway 12: UTF-8, sem BOM inicial e sem separadores de linha.
    lines = re.split(r'\r\n|\r|\n', content.removeprefix('\ufeff'))
    value = zlib.crc32(''.join(lines).encode('utf-8'))
    return value if value < 2**31 else value - 2**32


def expected_history(directory=MIGRATIONS):
    scripts = {}
    for path in directory.glob('V*.sql'):
        match = re.fullmatch(r'V([1-9][0-9]*)__([a-z0-9_]+)\.sql', path.name)
        if not match or match[1] in scripts:
            raise ValueError('Nome de migration inválido ou duplicado')
        scripts[match[1]] = (path.name, checksum(path.read_text(encoding='utf-8')))
    if not scripts:
        raise ValueError('Scripts de migration ausentes')
    return scripts


def validate_rows(rows, expected):
    found = set()
    for row in rows:
        if row['type'] == 'SCHEMA' and row['version'] is None and row['success']:
            continue
        version = row['version']
        if (row['type'] != 'SQL' or not row['success'] or version not in expected
                or version in found or (row['script'], row['checksum']) != expected[version]):
            raise ValueError('Histórico de migrations incompatível; nenhuma alteração foi aplicada')
        found.add(version)
    if found != set(expected):
        raise ValueError('Há migrations pendentes; aplique o release antes de iniciar a API')
    return len(found)


def validate(connect=None):
    connect = connect or LinkRepository().connect
    with connect() as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        rows = connection.execute('''SELECT version,type,script,checksum,success
            FROM guardiao.flyway_schema_history ORDER BY installed_rank''').fetchall()
    return validate_rows(rows, expected_history())


if __name__ == '__main__':
    try:
        count = validate()
    except Exception:
        raise SystemExit('Não foi possível validar as migrations. Confira histórico, destino e permissões.') from None
    print(f'Guardião: {count} migrations validadas; nenhuma escrita executada.')

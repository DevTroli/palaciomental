#!/usr/bin/env python3
"""Ensaio completo em cópia descartável, sem ler o .env do desenvolvedor."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4


def main():
    source = Path(__file__).resolve().parents[1]
    project = 'pm-guardiao-test-' + uuid4().hex[:10]
    with tempfile.TemporaryDirectory(prefix=project) as temporary:
        destination = Path(temporary)
        files = subprocess.check_output(
            ['git', 'ls-files', '-co', '--exclude-standard', '-z'], cwd=source).decode().split('\0')
        for name in set(files):
            if not name or name == '.env' or name.startswith('.env.') and name != '.env.example':
                continue
            path = source / name
            if path.is_file() and not path.is_symlink():
                target = destination / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        shutil.copy2(destination / '.env.example', destination / '.env')
        subprocess.run([sys.executable, 'scripts/configurar_dev.py'], cwd=destination, check=True)
        compose = destination / 'compose.yaml'
        text = compose.read_text()
        for binding in ('5433:5432', '8000:8000', '127.0.0.1:8080:8080'):
            text = text.replace(f'    ports:\n      - "{binding}"\n', '')
        if '    ports:' in text:
            raise RuntimeError('Revise as portas do Compose antes do ensaio isolado')
        binding = '      - .:/app\n'
        if text.count(binding) != 1:
            raise RuntimeError('Revise o volume Django antes do ensaio isolado')
        text = text.replace(binding,
                            '      - ./guardian_api/tests/check_django_integration.py:/tmp/check_guardiao.py:ro\n')
        compose.write_text(text)
        command = ['docker', 'compose', '-p', project, '-f', str(compose),
                   '--env-file', str(destination / '.env')]
        try:
            subprocess.run(command + ['up', '-d', '--build', '--wait', '--wait-timeout', '180'],
                           cwd=destination, check=True)
            subprocess.run(command + ['exec', '-T', '-e', 'GUARDIAN_DISPOSABLE_TEST=1', 'django',
                                      'python', 'manage.py', 'shell', '-c',
                                      'import runpy; runpy.run_path("/tmp/check_guardiao.py")["run"]()'],
                           cwd=destination, check=True)
        finally:
            # Somente recursos do projeto aleatório criado nesta execução.
            subprocess.run(command + ['down', '--volumes'], cwd=destination, check=True)


if __name__ == '__main__':
    main()

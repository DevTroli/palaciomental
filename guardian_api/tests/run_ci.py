"""Executa a suíte completa; integração omitida não pode produzir CI verde."""

import os
import unittest


def main():
    if os.environ.get('GUARDIAN_TEST_POSTGRES') != '1':
        raise SystemExit('GUARDIAN_TEST_POSTGRES=1 é obrigatório no CI')
    suite = unittest.defaultTestLoader.discover('guardian_api/tests', top_level_dir='.')
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or not result.testsRun:
        raise SystemExit('Suíte incompleta: falhas, testes pulados ou nenhum teste executado')


if __name__ == '__main__':
    main()

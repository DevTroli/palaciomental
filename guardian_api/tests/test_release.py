"""Falhas de release em bancos novos, exclusivos desta suíte."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from guardian_api.migrate import migrate
from guardian_api.migration_history import expected_history


@unittest.skipUnless(os.environ.get('GUARDIAN_TEST_POSTGRES') == '1', 'Requer PostgreSQL descartável')
class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.admin = psycopg.connect(host='127.0.0.1', port=55447, dbname='postgres',
                                    user='postgres', password='disposable-test-only', autocommit=True)
        database = 'guardian_release_' + uuid4().hex
        self.admin.execute(psycopg.sql.SQL('CREATE DATABASE {}').format(psycopg.sql.Identifier(database)))
        self.connection = psycopg.connect(host='127.0.0.1', port=55447, dbname=database,
                                         user='postgres', password='disposable-test-only', row_factory=dict_row)
        self.addCleanup(self.admin.close)
        self.addCleanup(self.connection.close)

    def test_failed_migration_rolls_back_schema_and_history(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / 'V1__broken.sql').write_text(
                'CREATE TABLE guardiao.partial(id integer); SELECT 1 / 0;', encoding='utf-8')
            with patch('guardian_api.migrate.MIGRATIONS', directory), patch(
                    'guardian_api.migrate.expected_history', return_value=expected_history(directory)):
                with self.assertRaises(psycopg.errors.DivisionByZero):
                    migrate(self.connection)
        row = self.connection.execute("SELECT to_regnamespace('guardiao') AS schema").fetchone()
        self.assertIsNone(row['schema'])

    def test_divergent_history_blocks_release_without_repair(self):
        self.assertEqual(migrate(self.connection), 12)
        self.connection.execute("UPDATE guardiao.flyway_schema_history SET checksum=0 WHERE version='1'")
        self.connection.commit()
        with self.assertRaises(ValueError):
            migrate(self.connection)
        rows = self.connection.execute('SELECT version, checksum FROM guardiao.flyway_schema_history').fetchall()
        self.assertEqual(len(rows), 12)
        self.assertEqual(next(row['checksum'] for row in rows if row['version'] == '1'), 0)

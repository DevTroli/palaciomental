import unittest

from guardian_api.migrate import migration_config


class MigrationConfigTests(unittest.TestCase):
    def test_release_uses_runtime_destination_with_separate_credentials(self):
        env = {'POSTGRES_HOST': 'database', 'POSTGRES_PORT': '5432', 'POSTGRES_DB': 'pm',
               'POSTGRES_USER': 'runtime', 'POSTGRES_PASSWORD': 'runtime-test-only',
               'GUARDIAO_MIGRATION_USER': 'migration-role', 'GUARDIAO_MIGRATION_PASSWORD': 'test-only'}
        config = migration_config(env)
        self.assertEqual((config['host'], config['port'], config['dbname']), ('database', 5432, 'pm'))
        self.assertEqual((config['user'], config['password']), ('migration-role', 'test-only'))
        for key in ('POSTGRES_HOST', 'POSTGRES_PORT', 'POSTGRES_DB',
                    'GUARDIAO_MIGRATION_USER', 'GUARDIAO_MIGRATION_PASSWORD'):
            with self.subTest(missing=key), self.assertRaises(ValueError):
                migration_config({**env, key: ''})
        for port in ('0', '65536', 'invalid'):
            with self.subTest(port=port), self.assertRaises(ValueError):
                migration_config({**env, 'POSTGRES_PORT': port})

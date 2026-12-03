import unittest
from pathlib import Path

from guardian_api.migration_history import checksum, expected_history, validate_rows


class MigrationHistoryTests(unittest.TestCase):
    def test_checksums_match_real_flyway_12_output(self):
        fixture = Path(__file__).parent / 'fixtures/flyway-12.4.0-checksums.csv'
        reference = {name: int(value) for name, value in
                     (line.split(',') for line in fixture.read_text().splitlines())}
        self.assertEqual(dict(expected_history().values()), reference)

    def test_checksum_ignores_line_endings_and_initial_bom_only(self):
        self.assertEqual(checksum('123456789'), -873187034)
        self.assertEqual(checksum('\ufeffSELECT 1;\r\nSELECT 2;'), checksum('SELECT 1;\nSELECT 2;'))
        self.assertNotEqual(checksum('SELECT 1;'), checksum('SELECT 2;'))

    def test_history_requires_every_version_and_exact_checksum(self):
        expected = expected_history()
        self.assertEqual(len(expected), 12)
        rows = [{'version': version, 'type': 'SQL', 'script': script,
                 'checksum': digest, 'success': True} for version, (script, digest) in expected.items()]
        self.assertEqual(validate_rows(rows, expected), 12)
        for invalid in (rows[:-1], rows + [rows[0]],
                        [{**rows[0], 'success': False}, *rows[1:]],
                        [{**rows[0], 'checksum': 0}, *rows[1:]]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_rows(invalid, expected)

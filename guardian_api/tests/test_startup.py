import unittest

from guardian_api.__main__ import trusted_proxies


class StartupTests(unittest.TestCase):
    def test_proxy_trust_requires_explicit_networks(self):
        self.assertEqual(trusted_proxies(''), '')
        self.assertEqual(trusted_proxies('127.0.0.1, ::1'), '127.0.0.1,::1')
        for value in ('*', '0.0.0.0/0', '::/0', 'untrusted.example.org'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                trusted_proxies(value)

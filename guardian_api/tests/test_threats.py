import base64
from datetime import datetime, timedelta, timezone
import hashlib
import unittest
from unittest.mock import AsyncMock

from guardian_api.threat_hashes import candidates
from guardian_api.threats import ThreatService


class HashTests(unittest.TestCase):
    def test_original_java_canonicalization_vectors(self):
        vectors = {
            'http://a.b.com/1/2.html?param=1': 'b.com/1/2.html?param=1',
            'https://Example.COM//página?x=um+dois#fragmento': 'example.com/p%C3%A1gina?x=um+dois',
            'https://example.com/a%20b/%25%32%35?ref=%252F&x=um+dois': 'example.com/a%20b/%25?ref=/&x=um+dois',
            'https://example.com/a/%2e%2e/segredo': 'example.com/segredo',
            'https://münchen.com/': 'xn--mnchen-3ya.com/',
        }
        for url, expression in vectors.items():
            with self.subTest(url=url):
                hashes, prefixes = candidates(url)
                self.assertIn(hashlib.sha256(expression.encode()).digest(), hashes)
                self.assertTrue(all(len(base64.b64decode(p)) == 4 for p in prefixes))
        self.assertEqual(len(candidates('http://a.b.com/1/2.html?param=1')[0]), 8)

    def test_unsupported_formats_do_not_produce_a_verdict(self):
        for url in ('http://127.0.0.1', 'https://example.com:99999', 'file:///etc/passwd',
                    'https://user@example.com', 'https://example.com/a%3Fb', 'https://service.invalid/'):
            with self.subTest(url=url):
                self.assertIsNone(candidates(url))


class ThreatTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_prefixes_are_sent_and_cached_without_refreshing_age(self):
        now = datetime.now(timezone.utc)
        transport = AsyncMock()
        transport.search.return_value = {'cacheDuration': '300s'}
        service = ThreatService(transport=transport, clock=lambda: now)
        first = await service.check('https://example.com/private?secret=not-sent')
        now += timedelta(minutes=10)
        second = await service.check('https://example.com/private?secret=not-sent')
        self.assertEqual(first, second)
        self.assertEqual(first['state'], 'NO_MATCH')
        transport.search.assert_awaited_once()
        self.assertTrue(all(len(base64.b64decode(p)) == 4 for p in transport.search.call_args.args[0]))

    async def test_threat_requires_full_hash_match_and_known_type(self):
        url = 'https://example.com/'
        full = candidates(url)[0][0]
        for attributes, expected in [([], 'THREAT'), (['CANARY'], 'UNVERIFIED')]:
            transport = AsyncMock()
            transport.search.return_value = {'cacheDuration': '300s', 'fullHashes': [{
                'fullHash': base64.b64encode(full).decode(),
                'fullHashDetails': [{'threatType': 'MALWARE', 'attributes': attributes}]}]}
            self.assertEqual((await ThreatService(transport=transport).check(url))['state'], expected)
        collision = full[:4] + bytes(b ^ 1 for b in full[4:])
        transport.search.return_value['fullHashes'][0]['fullHash'] = base64.b64encode(collision).decode()
        self.assertEqual((await ThreatService(transport=transport).check(url))['state'], 'NO_MATCH')

    async def test_missing_key_failure_and_old_threat_are_unverified(self):
        self.assertEqual((await ThreatService().check('https://example.com'))['state'], 'UNVERIFIED')
        transport = AsyncMock()
        transport.search.side_effect = TimeoutError()
        self.assertEqual((await ThreatService(transport=transport).check('https://example.com'))['state'], 'UNVERIFIED')
        transport.search.side_effect = None
        full = candidates('https://example.com/')[0][0]
        transport.search.return_value = {'cacheDuration': '7200s', 'fullHashes': [{
            'fullHash': base64.b64encode(full).decode(),
            'fullHashDetails': [{'threatType': 'SOCIAL_ENGINEERING'}]}]}
        now = datetime.now(timezone.utc)
        service = ThreatService(transport=transport, clock=lambda: now)
        self.assertEqual((await service.check('https://example.com/'))['state'], 'THREAT')
        now += timedelta(minutes=30)
        self.assertEqual((await service.check('https://example.com/'))['state'], 'UNVERIFIED')

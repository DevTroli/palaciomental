import unittest
from guardian_api.threat_protocol import SearchResponse, decode_response
from guardian_api.threats import parse_reply, evaluate


class ProtocolTests(unittest.TestCase):
    def test_binary_response_preserves_matches_attributes_and_unknown_types(self):
        response = SearchResponse()
        response.cache_duration.seconds = 300
        full = response.full_hashes.add(full_hash=b'abcd' + b'x' * 28)
        detail = full.full_hash_details.add(threat_type=1)
        for kind, attributes, expected in [(1, [], 'THREAT'), (2, [], 'THREAT'),
                                           (99, [], 'UNVERIFIED'), (1, [1], 'UNVERIFIED')]:
            detail.threat_type = kind
            detail.attributes[:] = attributes
            data = decode_response(response.SerializeToString())
            grouped, _ = parse_reply(data, ['YWJjZA=='])
            self.assertEqual(evaluate([full.full_hash], grouped['YWJjZA==']), expected)

    def test_empty_matches_and_invalid_binary(self):
        response = SearchResponse()
        response.cache_duration.seconds = 300
        grouped, ttl = parse_reply(decode_response(response.SerializeToString()), ['YWJjZA=='])
        self.assertEqual(grouped, {'YWJjZA==': []})
        self.assertEqual(ttl.total_seconds(), 86400)
        with self.assertRaises(ValueError):
            decode_response(b'\x12\xff')

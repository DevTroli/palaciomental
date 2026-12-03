from datetime import datetime, timezone
import os
import unittest
from unittest.mock import MagicMock, patch

from guardian_api.alerts import Sender


class AlertTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_delivery_policy_and_credentials_stay_in_expected_channel(self):
        env = {'STATUS_ALERT_DISCORD_WEBHOOK': 'https://discord.com/api/webhooks/123/test-only',
               'RESEND_API_KEY': 'test-only', 'DEFAULT_FROM_EMAIL': 'test@example.invalid',
               'STATUS_ALERT_EMAIL_TO': 'recipient@example.invalid'}
        event = {'event_id': 42, 'event_type': 'opened', 'journey': 'inicio',
                 'created_at': datetime.now(timezone.utc)}
        with patch.dict(os.environ, env):
            sender = Sender()
        for channel in ('discord', 'email'):
            for status, expected in ((204, 'SENT'), (429, 'RETRY'), (503, 'RETRY'), (403, 'REJECTED')):
                session = MagicMock()
                session.post.return_value.__aenter__.return_value.status = status
                with patch('guardian_api.alerts.aiohttp.ClientSession') as factory:
                    factory.return_value.__aenter__.return_value = session
                    self.assertEqual(await sender.send(channel, event), expected)
                arguments = session.post.call_args
                self.assertFalse(arguments.kwargs['allow_redirects'])
                if channel == 'email':
                    self.assertEqual(arguments.kwargs['headers']['Idempotency-Key'], 'pm-incident/42')
                else:
                    self.assertEqual(arguments.kwargs['headers'], {})
                    self.assertEqual(arguments.kwargs['json']['allowed_mentions'], {'parse': []})
            with patch('guardian_api.alerts.aiohttp.ClientSession', side_effect=TimeoutError):
                self.assertEqual(await sender.send(channel, event), 'RETRY' if channel == 'email' else 'UNKNOWN')

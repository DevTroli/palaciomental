import asyncio
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock, Mock, patch

from guardian_api.probe import Result
from guardian_api.worker import process_one, processing


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_claim_lifecycle_and_schedule(self):
        now = datetime.now(timezone.utc)
        repository = Mock()
        claim = {'link_id': 1, 'url': 'https://example.org/', 'lease_id': 'test', 'url_revision': 1}
        repository.claim.return_value = claim
        probe = Mock(verify=AsyncMock(return_value=Result('ACESSIVEL')))
        self.assertTrue(await process_one(repository, probe, lambda: now))
        arguments = repository.complete.call_args.args
        self.assertEqual(arguments[:3], (claim, 'ACESSIVEL', now))
        self.assertGreaterEqual(arguments[3], now + timedelta(hours=72))
        self.assertLessEqual(arguments[3], now + timedelta(hours=74))
        repository.release_domain.assert_called_once_with('example.org', 'test')

    async def test_busy_domain_releases_claim_without_network(self):
        repository = Mock()
        repository.claim.return_value = {'url': 'https://example.org', 'lease_id': 'test'}
        repository.acquire_domain.return_value = False
        probe = Mock(verify=AsyncMock())
        self.assertFalse(await process_one(repository, probe))
        probe.verify.assert_not_awaited()
        repository.release_claim.assert_called_once()

    async def test_probe_failure_releases_domain_without_false_result(self):
        repository = Mock()
        repository.claim.return_value = {'url': 'https://example.org', 'lease_id': 'test'}
        probe = Mock(verify=AsyncMock(side_effect=RuntimeError()))
        with self.assertRaises(RuntimeError):
            await process_one(repository, probe)
        repository.release_domain.assert_called_once()
        repository.complete.assert_not_called()

    async def test_processing_starts_enabled_jobs_and_stops_all(self):
        started, finished = [], []

        async def job(stop):
            started.append(stop)
            await stop.wait()
            finished.append(stop)

        for monitoring, count in ((False, 1), (True, 3)):
            started.clear()
            finished.clear()
            with patch('guardian_api.worker.enabled', return_value=monitoring), patch(
                    'guardian_api.worker.link_loop', job), patch(
                    'guardian_api.worker.monitor_loop', job), patch('guardian_api.worker.alert_loop', job):
                async with processing():
                    await asyncio.sleep(0)
                    self.assertEqual(len(started), count)
                    self.assertFalse(any(stop.is_set() for stop in started))
                self.assertEqual(len(finished), count)
                self.assertTrue(all(stop.is_set() for stop in finished))

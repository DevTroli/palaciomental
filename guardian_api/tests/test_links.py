import os
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from guardian_api.app import create_app


class LinkContractTests(unittest.TestCase):
    def setUp(self):
        self.repository = Mock()
        with patch.dict(os.environ, {'GUARDIAO_SERVICE_TOKEN': 'test-only'}, clear=True):
            self.client = TestClient(create_app(repository=self.repository),
                                     base_url='https://testserver',
                                     headers={'Authorization': 'Bearer test-only'})

    def test_batch_validation_precedes_any_write(self):
        invalid = [[], [{'link_id': 0, 'url': 'https://example.org'}],
                   [{'link_id': 1, 'url': 'https://user:password@example.org'}],
                   [{'link_id': 1, 'url': 'file:///etc/passwd'}],
                   [{'link_id': 1, 'url': 'https://example.org'}] * 2,
                   [{'link_id': i + 1, 'url': 'https://example.org'} for i in range(101)]]
        for links in invalid:
            with self.subTest(links=links):
                self.assertEqual(self.client.post('/v1/guardiao/links', json={'links': links}).status_code, 400)
        self.repository.enqueue.assert_not_called()

    def test_submission_accepts_existing_contract(self):
        links = [{'link_id': 123, 'url': 'https://example.org/path?q=1'}]
        response = self.client.post('/v1/guardiao/links', json={'links': links})
        self.assertEqual(response.status_code, 202)
        self.repository.enqueue.assert_called_once_with(links)

    def test_results_and_delete_keep_contract(self):
        self.repository.results.return_value = [
            {'link_id': 123, 'status': None, 'checked_at': None, 'failed_cycles': 0}]
        response = self.client.post('/v1/guardiao/links/results', json={'link_ids': [123]})
        self.assertEqual(response.json(), self.repository.results.return_value)
        self.assertEqual(self.client.delete('/v1/guardiao/links/123').status_code, 204)
        self.repository.delete.assert_called_once_with(123)
        self.assertEqual(self.client.delete('/v1/guardiao/links/0').status_code, 400)

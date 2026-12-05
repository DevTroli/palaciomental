from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from pydantic import ValidationError
from guardian_api.tenants import ProbeResult, routes


class TenantProbeTests(TestCase):
    def test_snapshots_route_distinct_tenants_and_reject_unknown_or_stale_domains(self):
        monitor = Mock()
        connection = Mock()
        monitor.connect.side_effect = lambda: nullcontext(connection)
        endpoint = next(route.endpoint for route in routes(monitor).routes if route.path.endswith('/sondagens'))
        for host in ('first.example.org', 'second.example.org'):
            organization = uuid4()
            connection.execute.return_value.fetchone.return_value = {'organization_id': organization}
            result = ProbeResult(origin='https://' + host, login=True, projetos=True, programas_e_turmas=False)
            with patch('guardian_api.tenants.enabled', return_value=True):
                self.assertEqual(endpoint(result).status_code, 204)
            query, params = connection.execute.call_args.args
            self.assertEqual(params, (host,))
            self.assertIn("synced_at >= now() - interval '10 minutes'", query)
            self.assertEqual([call.args[1] for call in monitor.record.call_args_list[-3:]],
                             [f'sondagem:{organization}:{key}' for key in ('login', 'projetos', 'programas_e_turmas')])
        monitor.record.reset_mock()
        connection.execute.return_value.fetchone.return_value = None
        with patch('guardian_api.tenants.enabled', return_value=True):
            self.assertEqual(endpoint(result).status_code, 404)
        monitor.record.assert_not_called()

    def test_no_dependent_checks_are_recorded_after_failed_login(self):
        monitor = Mock()
        connection = Mock()
        monitor.connect.return_value = nullcontext(connection)
        connection.execute.return_value.fetchone.return_value = {'organization_id': uuid4()}
        endpoint = next(route.endpoint for route in routes(monitor).routes if route.path.endswith('/sondagens'))
        result = ProbeResult(origin='https://first.example.org', login=False, projetos=False, programas_e_turmas=False)
        with patch('guardian_api.tenants.enabled', return_value=True):
            self.assertEqual(endpoint(result).status_code, 204)
            monitor.record.assert_called_once()
            self.assertEqual(endpoint(result.model_copy(update={'projetos': True})).status_code, 400)
        with patch('guardian_api.tenants.enabled', return_value=False):
            self.assertEqual(endpoint(result).status_code, 404)

    def test_only_exact_https_origins_are_accepted(self):
        for origin in ('http://first.example.org', 'https://user@first.example.org',
                       'https://first.example.org:443', 'https://first.example.org/',
                       'https://first.example.org?other=1', 'https://first.example.org#fragment',
                       'https://first.example.org.evil/path', 'https://127.0.0.1/private'):
            with self.subTest(origin=origin), self.assertRaises(ValidationError):
                ProbeResult(origin=origin, login=True, projetos=True, programas_e_turmas=True)
